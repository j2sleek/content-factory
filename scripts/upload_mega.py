#!/usr/bin/env python3
"""Copy generated voiceover folders to a MEGA folder with rclone.

The pipeline writes a self-contained folder for every brief:

    output/audio/<slug>/script.txt
    output/audio/<slug>/voice.wav
    output/audio/<slug>/mix.wav
    output/audio/<slug>/mix.mp3
    output/audio/<slug>/metadata.json

This script copies those files to ``mega:<MEGA_REMOTE_PATH>/<slug>/`` using one
rclone command. An optional ``--subfolder`` can isolate manual tests. One
command per run matters: MEGA can temporarily block an account that logs in too
often, and rclone logs in for every command.

Credentials are read from the environment and never printed:

* ``MEGA_EMAIL`` (required)
* ``MEGA_PASSWORD`` (required unless an obscured password is supplied)
* ``MEGA_PASSWORD_OBSCURED`` (optional, already processed by ``rclone obscure``)
* ``MEGA_2FA`` (optional, a current code for a one-off manual run)
* ``MEGA_2FA_SECRET`` (optional base32 TOTP secret for unattended runs)
* ``MEGA_REMOTE_PATH`` (optional, default ``AfricaStartupLedger/audio``)

The password is obscured at runtime with ``rclone obscure -`` (via stdin) so it
does not appear in a process listing.

Examples:
    python scripts/upload_mega.py --check
    python scripts/upload_mega.py --dry-run
    python scripts/upload_mega.py --source output/audio
    python scripts/upload_mega.py --source output/audio-test --subfolder test
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import os
import shlex
import shutil
import struct
import subprocess
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SOURCE = ROOT / "output" / "audio"
DEFAULT_REMOTE_PATH = "AfricaStartupLedger/audio"
DEFAULT_INCLUDE = ("script.txt", "voice.wav", "mix.wav", "mix.mp3", "metadata.json")


class MegaUploadError(RuntimeError):
    """A user-actionable MEGA upload error."""


def log(message: str) -> None:
    print(message, flush=True)


def resolve_path(value: str | Path) -> Path:
    path = Path(os.path.expanduser(str(value)))
    return path if path.is_absolute() else ROOT / path


def find_rclone() -> Optional[str]:
    """Return the rclone path, including the install script's fallback dir."""
    binary = shutil.which("rclone")
    if binary:
        return binary
    fallback = Path.home() / ".local" / "bin" / "rclone"
    if fallback.is_file() and os.access(fallback, os.X_OK):
        return str(fallback)
    return None


def rclone_binary() -> str:
    binary = find_rclone()
    if not binary:
        raise MegaUploadError(
            "rclone is not installed. Run `bash scripts/install_rclone.sh` or "
            "install rclone from https://rclone.org/install/."
        )
    return binary


def generate_totp(
    secret: str,
    *,
    timestamp: Optional[float] = None,
    digits: int = 6,
    period: int = 30,
) -> str:
    """Generate a standard TOTP code from a base32 secret."""
    normalized = "".join(secret.split()).upper().replace("-", "").rstrip("=")
    if not normalized:
        raise MegaUploadError("MEGA_2FA_SECRET is empty.")
    padding = "=" * ((8 - len(normalized) % 8) % 8)
    try:
        key = base64.b32decode(normalized + padding, casefold=True)
    except Exception as exc:
        raise MegaUploadError("MEGA_2FA_SECRET is not valid base32.") from exc
    counter = int((time.time() if timestamp is None else timestamp) // period)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % (
        10**digits
    )
    return f"{code:0{digits}d}"


def obscure_password(password: str) -> str:
    """Return an rclone-obscured password without exposing it in argv."""
    if not password:
        raise MegaUploadError("MEGA_PASSWORD is empty.")
    result = subprocess.run(
        [rclone_binary(), "obscure", "-", "--config", "/dev/null"],
        input=f"{password}\n",
        capture_output=True,
        text=True,
        check=False,
    )
    obscured = (result.stdout or "").strip()
    if result.returncode != 0 or not obscured:
        detail = (result.stderr or result.stdout or "").strip()
        raise MegaUploadError(f"Could not obscure the MEGA password: {detail}")
    return obscured


def build_rclone_env(
    email: str,
    *,
    password: str = "",
    password_obscured: str = "",
    twofa: str = "",
    base_env: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    """Build a child environment that defines a virtual ``mega`` remote."""
    email = email.strip()
    if not email:
        raise MegaUploadError("MEGA_EMAIL is not set.")
    obscured = password_obscured.strip()
    if password:
        # Always obscure a readable password at runtime. When an obscured value
        # is also supplied, compare the two so a stale or mistyped secret shows
        # up here instead of failing later inside rclone with an opaque
        # "couldn't decrypt password" error.
        runtime_obscured = obscure_password(password)
        if obscured and obscured != runtime_obscured:
            log(
                "WARNING: MEGA_PASSWORD_OBSCURED does not match MEGA_PASSWORD; "
                "using MEGA_PASSWORD."
            )
        obscured = runtime_obscured
    if not obscured:
        raise MegaUploadError(
            "MEGA_PASSWORD or MEGA_PASSWORD_OBSCURED is required. "
            "MEGA_PASSWORD_OBSCURED must be the output of `rclone obscure`, "
            "not the plain password."
        )

    env = dict(base_env if base_env is not None else os.environ)
    # Do not pass the readable password (or the MEGA-specific settings) to the
    # rclone process. Only the obscured value is needed.
    for key in (
        "MEGA_EMAIL",
        "MEGA_PASSWORD",
        "MEGA_PASSWORD_OBSCURED",
        "MEGA_2FA",
        "MEGA_2FA_SECRET",
        "RCLONE_CONFIG_MEGA_TYPE",
        "RCLONE_CONFIG_MEGA_USER",
        "RCLONE_CONFIG_MEGA_PASS",
        "RCLONE_CONFIG_MEGA_2FA",
    ):
        env.pop(key, None)
    env.update(
        {
            "RCLONE_CONFIG_MEGA_TYPE": "mega",
            "RCLONE_CONFIG_MEGA_USER": email,
            "RCLONE_CONFIG_MEGA_PASS": obscured,
        }
    )
    twofa = twofa.strip()
    if twofa:
        env["RCLONE_CONFIG_MEGA_2FA"] = twofa
    return env


def remote_target(remote_path: str, subfolder: str = "") -> str:
    """Return a ``mega:`` destination, normalising slashes and prefixes."""
    raw = (remote_path or DEFAULT_REMOTE_PATH).strip()
    if raw.startswith("mega:"):
        raw = raw[len("mega:") :]
    parts = [part for part in raw.strip("/").split("/") if part]
    sub_parts = [part for part in (subfolder or "").strip("/").split("/") if part]
    parts.extend(sub_parts)
    return "mega:" + "/".join(parts)


def find_upload_files(source: Path, include_names: Sequence[str]) -> List[Path]:
    """Return matching files under source, preserving a stable order."""
    names = set(include_names)
    if not source.exists():
        return []
    if source.is_file():
        return [source] if source.name in names else []
    return sorted(
        path for path in source.rglob("*") if path.is_file() and path.name in names
    )


def build_copy_command(
    binary: str,
    source: Path,
    destination: str,
    include_names: Sequence[str],
    *,
    ignore_existing: bool = True,
) -> List[str]:
    command = [
        binary,
        "copy",
        str(source),
        destination,
        "--config",
        "/dev/null",
    ]
    for name in include_names:
        command.extend(["--include", name])
    if ignore_existing:
        command.append("--ignore-existing")
    command.extend(
        [
            "--transfers",
            "2",
            "--checkers",
            "2",
            "--retries",
            "3",
            "--low-level-retries",
            "5",
            "--stats",
            "30s",
            "--stats-one-line",
            "--log-level",
            "INFO",
        ]
    )
    return command


def check_environment(args: argparse.Namespace) -> int:
    source = resolve_path(args.source)
    destination = remote_target(args.remote, args.subfolder)
    files = find_upload_files(source, args.includes)
    binary = find_rclone()
    log(f"rclone: {binary or 'MISSING'}")
    if binary:
        version = subprocess.run(
            [binary, "version"],
            capture_output=True,
            text=True,
            check=False,
        )
        first_line = (version.stdout or "").splitlines()
        log(f"rclone version: {first_line[0] if first_line else 'unknown'}")
    log(f"Source: {source} ({'found' if source.exists() else 'MISSING'})")
    log(f"Matching files: {len(files)}")
    log(f"Destination: {destination}")
    log(f"MEGA_EMAIL: {'set' if os.environ.get('MEGA_EMAIL') else 'not set'}")
    if os.environ.get("MEGA_PASSWORD"):
        password_status = "set (plain, obscured at runtime)"
    elif os.environ.get("MEGA_PASSWORD_OBSCURED"):
        password_status = "set (obscured)"
    else:
        password_status = "not set"
    log(f"MEGA_PASSWORD: {password_status}")
    if os.environ.get("MEGA_2FA"):
        log("MEGA_2FA: set (current code)")
    elif os.environ.get("MEGA_2FA_SECRET"):
        log("MEGA_2FA_SECRET: set (a fresh code will be generated at upload time)")
    else:
        log("MEGA_2FA: not set")
    return 0


def run_upload(args: argparse.Namespace) -> int:
    source = resolve_path(args.source)
    if not source.exists():
        raise MegaUploadError(f"Source not found: {source}")
    files = find_upload_files(source, args.includes)
    if not files:
        log(f"No matching files found under {source}; nothing to upload.")
        return 0

    destination = remote_target(args.remote, args.subfolder)
    command = build_copy_command(
        "rclone",
        source,
        destination,
        args.includes,
        ignore_existing=not args.no_ignore_existing,
    )
    if args.dry_run:
        log(f"Dry run: {shlex.join(command)}")
        log(f"Matched {len(files)} file(s) under {source}.")
        return 0

    email = os.environ.get("MEGA_EMAIL", "")
    password = os.environ.get("MEGA_PASSWORD", "")
    password_obscured = os.environ.get("MEGA_PASSWORD_OBSCURED", "")
    twofa = os.environ.get("MEGA_2FA", "").strip()
    twofa_secret = os.environ.get("MEGA_2FA_SECRET", "").strip()

    binary = rclone_binary()
    command[0] = binary
    env = build_rclone_env(
        email,
        password=password,
        password_obscured=password_obscured,
        twofa=twofa,
    )
    if not twofa and twofa_secret:
        # Generate as late as possible so the 30-second TOTP window is fresh.
        env["RCLONE_CONFIG_MEGA_2FA"] = generate_totp(twofa_secret)
        log("Generated a fresh MEGA 2FA code from MEGA_2FA_SECRET.")
    log(f"Uploading {len(files)} file(s) from {source}")
    log(f"Destination: {destination}")
    result = subprocess.run(command, env=env, check=False)
    if result.returncode != 0:
        raise MegaUploadError(
            f"rclone copy failed with exit {result.returncode}. Check the log above."
        )
    log("MEGA upload complete.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Upload generated voiceover files to a MEGA folder with rclone.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--source",
        default=str(DEFAULT_SOURCE),
        help=f"File or directory to upload (default: {DEFAULT_SOURCE}).",
    )
    parser.add_argument(
        "--remote",
        default=os.environ.get("MEGA_REMOTE_PATH") or DEFAULT_REMOTE_PATH,
        help=(
            "MEGA folder, with or without the mega: prefix "
            f"(default: {DEFAULT_REMOTE_PATH})."
        ),
    )
    parser.add_argument(
        "--subfolder",
        default="",
        help=(
            "Optional subfolder under the remote path, for example `test`. "
            "Production uses the slug directly so re-runs do not duplicate "
            "historical episodes under a new date."
        ),
    )
    parser.add_argument(
        "--include",
        action="append",
        dest="includes",
        metavar="FILENAME",
        help=(
            "Filename to upload; repeat for more than one. "
            f"Default: {', '.join(DEFAULT_INCLUDE)}."
        ),
    )
    parser.add_argument(
        "--no-ignore-existing",
        action="store_true",
        help="Re-upload files that already exist in MEGA.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Show rclone, source, destination, and credential status without uploading.",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        dest="list_remote",
        help="List the company folders under the remote path.",
    )
    parser.add_argument(
        "--delete",
        action="store_true",
        help="Purge the folder named by --subfolder instead of uploading.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the rclone command without uploading or reading credentials.",
    )
    return parser


def log_failure(message: str) -> None:
    """Log an error, and surface it as an annotation on GitHub Actions.

    Both MEGA steps use ``continue-on-error`` so a storage outage cannot throw
    away a finished audio run. The annotation keeps the failure visible in the
    run summary instead of hiding behind a green check mark.
    """
    log(f"ERROR: {message}")
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::warning title=MEGA upload failed::{message}", flush=True)


def _remote_env() -> Dict[str, str]:
    """Build the rclone environment for a non-upload MEGA command."""
    twofa = os.environ.get("MEGA_2FA", "").strip()
    twofa_secret = os.environ.get("MEGA_2FA_SECRET", "").strip()
    env = build_rclone_env(
        os.environ.get("MEGA_EMAIL", ""),
        password=os.environ.get("MEGA_PASSWORD", ""),
        password_obscured=os.environ.get("MEGA_PASSWORD_OBSCURED", ""),
        twofa=twofa,
    )
    if not twofa and twofa_secret:
        env["RCLONE_CONFIG_MEGA_2FA"] = generate_totp(twofa_secret)
        log("Generated a fresh MEGA 2FA code from MEGA_2FA_SECRET.")
    return env


def list_remote(args: argparse.Namespace) -> int:
    """List the company folders under the configured MEGA path."""
    destination = remote_target(args.remote, args.subfolder)
    command = [
        rclone_binary(),
        "lsf",
        destination,
        "--dirs-only",
        "--config",
        "/dev/null",
    ]
    if args.dry_run:
        log(f"Dry run: {shlex.join(command)}")
        return 0
    log(f"Listing {destination}")
    result = subprocess.run(command, env=_remote_env(), check=False)
    if result.returncode != 0:
        raise MegaUploadError(
            f"rclone lsf failed with exit {result.returncode}. Check the log above."
        )
    return 0


def delete_remote(args: argparse.Namespace) -> int:
    """Purge one company folder from MEGA."""
    if not args.subfolder.strip():
        raise MegaUploadError("--delete requires --subfolder naming the folder to purge.")
    destination = remote_target(args.remote, args.subfolder)
    command = [
        rclone_binary(),
        "purge",
        destination,
        "--config",
        "/dev/null",
        "--verbose",
    ]
    if args.dry_run:
        log(f"Dry run: {shlex.join(command)}")
        return 0
    log(f"Purging {destination}")
    result = subprocess.run(command, env=_remote_env(), check=False)
    if result.returncode != 0:
        raise MegaUploadError(
            f"rclone purge failed with exit {result.returncode}. Check the log above."
        )
    log("MEGA folder removed.")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.includes = list(args.includes or DEFAULT_INCLUDE)
    try:
        if args.check:
            return check_environment(args)
        if args.list_remote:
            return list_remote(args)
        if args.delete:
            return delete_remote(args)
        return run_upload(args)
    except MegaUploadError as exc:
        log_failure(str(exc))
        return 1
    except KeyboardInterrupt:
        log("Interrupted.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
