#!/usr/bin/env python3
"""Generate a finished voiceover with a music bed for The Africa Startup Ledger.

The provider split is deliberate:

* ElevenLabs text-to-speech returns a dry voice track.
* Eleven Music (or the bundled theme) returns an instrumental bed.
* ffmpeg sidechain-compresses the bed under the voice and exports a loudness-
  normalised WAV plus a 320 kbps MP3.

Examples:
    python scripts/voiceover.py --from-sheet --limit 1
    python scripts/voiceover.py --text-file /tmp/script.txt --name sample
    python scripts/voiceover.py --from-sheet --limit 3 --only-missing
    python scripts/voiceover.py --list-voices
    python scripts/voiceover.py --check
    python scripts/voiceover.py --text "..." --dry-run

A blank ELEVENLABS_API_KEY or voice ID is fine for --dry-run and --check, but a
real ElevenLabs generation needs both. The bundled theme is used automatically
when Eleven Music is unavailable.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.tts_text import (  # noqa: E402
    chunk_text,
    estimate_duration_seconds,
    prepare_tts_text,
)

CONFIG_PATH = ROOT / "config" / "audio.yaml"
ELEVENLABS_API = "https://api.elevenlabs.io"
TTS_FALLBACK_FORMAT = "mp3_44100_128"
AUDIO_COLUMNS = ["Audio Path", "Audio Status", "Audio Generated At"]


class VoiceoverError(RuntimeError):
    """A user-actionable audio generation error."""


DEFAULT_CONFIG: Dict[str, Any] = {
    "provider": "elevenlabs",
    "voice": {
        "voice_id": "",
        "model_id": "eleven_multilingual_v2",
        "output_format": "mp3_44100_192",
        "language_code": "",
        "seed": 20261107,
        "apply_text_normalization": "on",
        "max_chars": 4500,
        "voice_settings": {
            "stability": 0.45,
            "similarity_boost": 0.80,
            "style": 0.0,
            "use_speaker_boost": True,
        },
        "pronunciation_dictionary_locators": [],
    },
    "music": {
        "provider": "bundled",
        "model_id": "music_v2_5",
        "prompt": (
            "Instrumental news bed for a 90-second African startup funding brief. "
            "Warm Afrobeat-inspired percussion, restrained marimba and kalimba motif, "
            "deep soft bass, modern minimal production. Confident, optimistic, "
            "curious, never triumphant or distracting. No vocals, no lyrics, no "
            "spoken word. Leave space in the midrange for a narrator."
        ),
        "force_instrumental": True,
        "output_format": "mp3_44100_192",
        "fallback_file": "assets/audio/ledger-theme-miromax-loop.mp3",
    },
    "mix": {
        "sample_rate": 48000,
        "channels": 2,
        "voice_delay_ms": 600,
        "tail_seconds": 2.0,
        "voice_gain_db": 0.0,
        "music_gain_db": -14.0,
        "ducking": {
            "threshold": 0.03,
            "ratio": 12,
            "attack_ms": 80,
            "release_ms": 500,
            "makeup": 1.0,
        },
        "loudness": {"target_lufs": -16.0, "true_peak_db": -1.5, "lra": 11.0},
        "fade_in_seconds": 1.5,
        "fade_out_seconds": 3.0,
    },
    "outputs": {
        "directory": "output/audio",
        "wav": True,
        "mp3": True,
        "mp3_bitrate": "320k",
        "keep_stems": True,
    },
    "local": {
        "provider": "command",
        "device": "auto",
        "reference_audio": "",
        "command": "",
        "timeout_seconds": 600,
    },
}


def log(message: str) -> None:
    print(message, flush=True)


def resolve_path(value: str | Path) -> Path:
    path = Path(os.path.expanduser(str(value)))
    return path if path.is_absolute() else ROOT / path


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_config(path: Optional[str] = None) -> Dict[str, Any]:
    config_path = resolve_path(path) if path else CONFIG_PATH
    loaded: Dict[str, Any] = {}
    if config_path.exists():
        with open(config_path, encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
        if isinstance(data, dict):
            loaded = data
    config = _deep_merge(DEFAULT_CONFIG, loaded)

    # Environment overrides are convenient for GitHub Actions and one-off runs.
    if os.environ.get("ELEVENLABS_VOICE_ID"):
        config["voice"]["voice_id"] = os.environ["ELEVENLABS_VOICE_ID"].strip()
    if os.environ.get("ELEVENLABS_TTS_MODEL"):
        config["voice"]["model_id"] = os.environ["ELEVENLABS_TTS_MODEL"].strip()
    if os.environ.get("ELEVENLABS_MUSIC_PROVIDER"):
        config["music"]["provider"] = os.environ["ELEVENLABS_MUSIC_PROVIDER"].strip()
    if os.environ.get("AUDIO_OUTPUT_DIR"):
        config["outputs"]["directory"] = os.environ["AUDIO_OUTPUT_DIR"].strip()
    if os.environ.get("AUDIO_MUSIC_GAIN_DB"):
        raw_gain = os.environ["AUDIO_MUSIC_GAIN_DB"].strip()
        try:
            config["mix"]["music_gain_db"] = float(raw_gain)
        except ValueError as exc:
            raise VoiceoverError(
                f"AUDIO_MUSIC_GAIN_DB must be a number, got {raw_gain!r}."
            ) from exc
    config["_api_key"] = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    return config


def slugify(value: str) -> str:
    text = re.sub(r"[^a-zA-Z0-9]+", "-", str(value or "")).strip("-").lower()
    return text[:70] or "voiceover"


def _record_slug(record: Dict[str, Any]) -> str:
    text = str(record.get("text", ""))
    name = record.get("name") or record.get("Startup") or "voiceover"
    deal_id = str(record.get("deal_id") or record.get("Deal ID") or "")
    base = slugify(name)
    if deal_id:
        suffix = hashlib.sha1(deal_id.encode("utf-8")).hexdigest()[:8]
    else:
        suffix = hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    return f"{base}-{suffix}"


def _record_from_sheet(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    text = str(row.get("Voiceover Script") or "").strip()
    if not text or len(text) < 40:
        return None
    status = str(row.get("Status") or "").strip().lower()
    if status in {"rejected", "failed", "error"}:
        return None
    return {
        "text": text,
        "name": row.get("Startup") or "voiceover",
        "deal_id": row.get("Deal ID") or "",
        "title": row.get("YouTube Title") or "",
        "status": row.get("Status") or "",
        "source": "shorts_scripts",
    }


def _record_from_mapping(item: Dict[str, Any], source: str) -> Optional[Dict[str, Any]]:
    text = (
        item.get("voiceover_script")
        or item.get("voiceover")
        or item.get("script")
        or item.get("text")
        or ""
    )
    text = str(text).strip()
    if not text:
        return None
    return {
        "text": text,
        "name": (
            item.get("canonical_company_name")
            or item.get("Startup")
            or item.get("startup")
            or item.get("name")
            or "voiceover"
        ),
        "deal_id": item.get("id") or item.get("Deal ID") or item.get("deal_id") or "",
        "title": item.get("youtube_title") or item.get("YouTube Title") or "",
        "source": source,
    }


def load_records(args: argparse.Namespace) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []

    if args.text:
        records.append({"text": args.text, "name": args.name or "voiceover", "source": "text"})
    if args.text_file:
        path = resolve_path(args.text_file)
        if not path.exists():
            raise VoiceoverError(f"Text file not found: {path}")
        records.append(
            {
                "text": path.read_text(encoding="utf-8"),
                "name": args.name or path.stem,
                "source": str(path),
            }
        )
    if args.input_json:
        path = resolve_path(args.input_json)
        if not path.exists():
            raise VoiceoverError(f"JSON input not found: {path}")
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            if isinstance(data.get("scripts"), list):
                items = data["scripts"]
            elif isinstance(data.get("results"), list):
                items = data["results"]
            else:
                items = [data]
        elif isinstance(data, list):
            items = data
        else:
            raise VoiceoverError("JSON input must be an object or a list.")
        for item in items:
            if isinstance(item, dict):
                record = _record_from_mapping(item, str(path))
                if record:
                    records.append(record)
    if args.from_sheet:
        try:
            from scripts.pipeline_io import read_sheet

            rows = read_sheet("shorts_scripts")
        except Exception as exc:
            raise VoiceoverError(
                "Could not read the shorts_scripts sheet. Set SHEET_ID and "
                "GOOGLE_SERVICE_ACCOUNT_JSON, or use --text/--input-json. "
                f"Details: {exc}"
            ) from exc
        for row in reversed(rows):
            record = _record_from_sheet(row)
            if not record:
                continue
            # Respect the sheet: a row marked ready already has audio somewhere
            # (MEGA/artifact). Only re-render it when the caller asks for it.
            audio_status = str(row.get("Audio Status") or "").strip().lower()
            if not args.force and audio_status in {"ready", "complete", "done"}:
                continue
            records.append(record)

    if not records:
        raise VoiceoverError(
            "No script text found. Use --text, --text-file, --input-json, or "
            "--from-sheet."
        )

    # De-duplicate identical scripts while preserving input order.
    seen = set()
    unique: List[Dict[str, Any]] = []
    for record in records:
        digest = hashlib.sha1(str(record.get("text", "")).encode("utf-8")).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        unique.append(record)

    if args.name:
        unique = unique[:1]
    if args.only:
        wanted = {value.strip().lower() for value in args.only.split(",") if value.strip()}
        unique = [
            record
            for record in unique
            if record["slug"].lower() in wanted
            or str(record.get("name") or "").strip().lower() in wanted
        ]
        if not unique:
            raise VoiceoverError(
                "No records matched --only: " + ", ".join(sorted(wanted))
            )
    limit = 0 if args.all else max(1, int(args.limit or 1))
    if limit:
        unique = unique[:limit]
    for record in unique:
        record["slug"] = slugify(args.name) if args.name else _record_slug(record)
    return unique


def _require_binary(name: str) -> None:
    if not shutil.which(name):
        raise VoiceoverError(f"{name} is required but was not found on PATH.")


def require_audio_tools() -> None:
    _require_binary("ffmpeg")
    _require_binary("ffprobe")


def _run(cmd: List[str], timeout: Optional[int] = None) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise VoiceoverError(f"Command not found: {cmd[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise VoiceoverError(f"Command timed out: {' '.join(cmd[:3])}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        tail = "\n".join(detail[-8:])
        raise VoiceoverError(f"Command failed ({cmd[0]}):\n{tail}")
    return result


def ffprobe_duration(path: Path) -> float:
    result = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=nw=1:nk=1",
            str(path),
        ],
        timeout=60,
    )
    try:
        return float((result.stdout or "0").strip())
    except ValueError as exc:
        raise VoiceoverError(f"Could not read audio duration: {path}") from exc


def _api_error(response: requests.Response) -> str:
    try:
        body = response.json()
        detail = json.dumps(body, ensure_ascii=False)[:1200]
    except ValueError:
        detail = (response.text or "")[:1200]
    return f"HTTP {response.status_code}: {detail}"


def _elevenlabs_headers(api_key: str, accept: str = "audio/mpeg") -> Dict[str, str]:
    return {
        "xi-api-key": api_key,
        "Content-Type": "application/json",
        "Accept": accept,
    }


def _tts_url(voice_id: str, output_format: str) -> str:
    quoted_voice = requests.utils.quote(voice_id, safe="")
    quoted_format = requests.utils.quote(output_format, safe="")
    return f"{ELEVENLABS_API}/v1/text-to-speech/{quoted_voice}?output_format={quoted_format}"


def _music_url(output_format: str) -> str:
    quoted_format = requests.utils.quote(output_format, safe="")
    return f"{ELEVENLABS_API}/v1/music?output_format={quoted_format}"


def _display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT))
    except ValueError:
        return str(path.resolve())


def _file_sha256(path: Optional[Path]) -> Optional[str]:
    """Return the sha256 of a file, or None when it is missing."""
    if not path or not path.exists():
        return None
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _post_with_retry(
    url: str,
    *,
    headers: Dict[str, str],
    payload: Dict[str, Any],
    timeout: int = 180,
) -> requests.Response:
    last_error: Optional[Exception] = None
    for attempt in range(4):
        try:
            response = requests.post(url, headers=headers, json=payload, timeout=timeout)
        except requests.RequestException as exc:
            last_error = exc
            if attempt == 3:
                break
            time.sleep(2 ** attempt)
            continue
        if response.status_code == 429:
            if attempt == 3:
                return response
            wait = 2 ** attempt
            log(f"  rate limited; retrying in {wait}s")
            time.sleep(wait)
            continue
        return response
    raise VoiceoverError(f"Network error calling ElevenLabs: {last_error}")


def _write_audio_response(response: requests.Response, destination: Path) -> None:
    content_type = (response.headers.get("content-type") or "").lower()
    if "json" in content_type:
        try:
            data = response.json()
        except ValueError as exc:
            raise VoiceoverError("ElevenLabs returned an unreadable JSON response.") from exc
        encoded = data.get("audio_base64") or data.get("audio")
        if not encoded:
            raise VoiceoverError(f"ElevenLabs returned JSON without audio: {data}")
        destination.write_bytes(base64.b64decode(encoded))
    else:
        if not response.content:
            raise VoiceoverError("ElevenLabs returned an empty audio response.")
        destination.write_bytes(response.content)


def elevenlabs_tts(
    text: str,
    config: Dict[str, Any],
    work_dir: Path,
    *,
    dry_run: bool = False,
) -> Tuple[Path, str, List[str]]:
    api_key = config.get("_api_key") or ""
    voice = config["voice"]
    voice_id = str(voice.get("voice_id") or "").strip()
    if not dry_run and not api_key:
        raise VoiceoverError(
            "ELEVENLABS_API_KEY is not set. Add it to the environment or use "
            "--music-file/--dry-run."
        )
    if not dry_run and not voice_id:
        raise VoiceoverError(
            "No voice ID configured. Set voice.voice_id in config/audio.yaml or "
            "ELEVENLABS_VOICE_ID."
        )

    clean_text = prepare_tts_text(text)
    if not clean_text:
        raise VoiceoverError("The script is empty after TTS text cleanup.")
    chunks = chunk_text(clean_text, max_chars=int(voice.get("max_chars") or 4500))
    if dry_run:
        log(
            f"  [plan] ElevenLabs TTS: voice={voice_id or '<unset>'}, "
            f"model={voice.get('model_id')}, chunks={len(chunks)}, "
            f"chars={len(clean_text)}, estimated={estimate_duration_seconds(clean_text):.1f}s"
        )
        return work_dir / "voice.wav", clean_text, chunks

    require_audio_tools()
    output_format = str(voice.get("output_format") or "mp3_44100_192")
    url = _tts_url(voice_id, output_format)
    headers = _elevenlabs_headers(api_key)
    chunks_dir = work_dir / "tts_chunks"
    chunks_dir.mkdir(parents=True, exist_ok=True)

    chunk_files: List[Path] = []
    request_ids: List[str] = []
    previous_text = ""
    for index, chunk in enumerate(chunks):
        next_text = chunks[index + 1][:1000] if index + 1 < len(chunks) else ""
        payload: Dict[str, Any] = {
            "text": chunk,
            "model_id": voice.get("model_id") or "eleven_multilingual_v2",
            "voice_settings": voice.get("voice_settings") or {},
            "apply_text_normalization": voice.get("apply_text_normalization") or "on",
        }
        if voice.get("seed") is not None:
            payload["seed"] = voice.get("seed")
        if previous_text:
            payload["previous_text"] = previous_text[-1000:]
        if next_text:
            payload["next_text"] = next_text
        if request_ids:
            payload["previous_request_ids"] = request_ids[-3:]
        if voice.get("language_code"):
            payload["language_code"] = voice["language_code"]
        if voice.get("pronunciation_dictionary_locators"):
            payload["pronunciation_dictionary_locators"] = voice[
                "pronunciation_dictionary_locators"
            ]

        log(f"  ElevenLabs TTS chunk {index + 1}/{len(chunks)} ({len(chunk)} chars)")
        response = _post_with_retry(
            url,
            headers=headers,
            payload=payload,
            timeout=240,
        )
        if response.status_code == 422 and output_format != TTS_FALLBACK_FORMAT:
            log("  output format rejected; retrying at 128 kbps")
            output_format = TTS_FALLBACK_FORMAT
            url = _tts_url(voice_id, output_format)
            response = _post_with_retry(
                url,
                headers=headers,
                payload=payload,
                timeout=240,
            )
        if response.status_code != 200:
            # Older models/accounts reject optional fields. Retry once with the
            # smallest payload that still carries the script and voice.
            if response.status_code in {400, 422}:
                minimal = {
                    "text": chunk,
                    "model_id": payload.get("model_id"),
                    "voice_settings": payload.get("voice_settings") or {},
                }
                response = _post_with_retry(
                    url,
                    headers=headers,
                    payload=minimal,
                    timeout=240,
                )
        if response.status_code != 200:
            raise VoiceoverError(f"ElevenLabs TTS failed: {_api_error(response)}")

        chunk_path = chunks_dir / f"chunk-{index:03d}.mp3"
        _write_audio_response(response, chunk_path)
        chunk_files.append(chunk_path)
        request_id = response.headers.get("request-id")
        if request_id:
            request_ids.append(request_id)
        previous_text = chunk

    voice_wav = work_dir / "voice.wav"
    concat_list = work_dir / "tts_concat.txt"
    concat_list.write_text(
        "".join(f"file '{path.as_posix()}'\n" for path in chunk_files),
        encoding="utf-8",
    )
    _run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
            "-ar",
            str(config["mix"].get("sample_rate", 48000)),
            "-ac",
            "1",
            "-c:a",
            "pcm_s24le",
            str(voice_wav),
        ],
        timeout=180,
    )
    return voice_wav, clean_text, chunks


def _fallback_music_path(config: Dict[str, Any]) -> Path:
    return resolve_path(config["music"].get("fallback_file") or "")


def ensure_bundled_music(config: Dict[str, Any], destination: Path) -> Tuple[Path, Path]:
    """Copy the bundled bed to ``destination`` and return (destination, source)."""
    fallback = _fallback_music_path(config)
    if not fallback.exists():
        # The configured bed is normally the third-party loop edit. If it is
        # missing, use the committed original theme rather than generating a
        # different track under the third-party filename.
        original = resolve_path("assets/audio/ledger-theme-96s.mp3")
        if original.exists():
            log(f"  Bundled theme {fallback.name} missing; using {original.name}")
            fallback = original
        else:
            log(f"  Bundled music missing; generating {original}")
            try:
                from scripts.make_brand_music import render_theme

                wav_path = original.with_suffix(".wav")
                render_theme(str(wav_path), str(original))
            except Exception as exc:
                raise VoiceoverError(
                    "No Eleven Music track and the bundled theme is missing. "
                    "Run scripts/make_brand_music.py or set music.fallback_file. "
                    f"Details: {exc}"
                ) from exc
            fallback = original
    destination.parent.mkdir(parents=True, exist_ok=True)
    if fallback.resolve() != destination.resolve():
        shutil.copy2(fallback, destination)
    return destination, fallback


def _music_target_seconds(voice_duration: float, config: Dict[str, Any]) -> float:
    mix = config["mix"]
    delay = float(mix.get("voice_delay_ms", 600)) / 1000.0
    tail = float(mix.get("tail_seconds", 2.0))
    return max(10.0, min(600.0, voice_duration + delay + tail + 2.0))


def eleven_music(
    voice_duration: float,
    config: Dict[str, Any],
    work_dir: Path,
    *,
    dry_run: bool = False,
) -> Tuple[Path, str, bool, Optional[Path]]:
    """Return (music_path, provider_used, generated, theme_source)."""
    music = config["music"]
    provider = str(music.get("provider") or "elevenlabs").lower()
    target = _music_target_seconds(voice_duration, config)
    destination = work_dir / "music.mp3"

    if dry_run:
        log(
            f"  [plan] music provider={provider}, target={target:.1f}s, "
            f"model={music.get('model_id')}, fallback={music.get('fallback_file')}"
        )
        return destination, provider, False, _fallback_music_path(config)

    if provider == "none":
        return destination, "none", False, None
    if provider == "bundled":
        destination, theme_source = ensure_bundled_music(config, destination)
        return destination, "bundled", False, theme_source

    api_key = config.get("_api_key") or ""
    if not api_key:
        log("  ELEVENLABS_API_KEY missing; using bundled theme.")
        destination, theme_source = ensure_bundled_music(config, destination)
        return destination, "bundled", False, theme_source

    payload: Dict[str, Any] = {
        "prompt": music.get("prompt") or DEFAULT_CONFIG["music"]["prompt"],
        "music_length_ms": int(round(target * 1000)),
        "model_id": music.get("model_id") or "music_v2_5",
        "force_instrumental": bool(music.get("force_instrumental", True)),
    }
    output_format = str(music.get("output_format") or "mp3_44100_192")
    url = _music_url(output_format)
    headers = _elevenlabs_headers(api_key)
    log(f"  Eleven Music: {target:.1f}s bed with {payload['model_id']}")
    response = _post_with_retry(
        url,
        headers=headers,
        payload=payload,
        timeout=300,
    )
    if response.status_code != 200:
        # Music output formats vary by plan/model. Try the broadly compatible
        # 128 kbps format before giving up.
        if response.status_code in {400, 422}:
            alternative = "mp3_44100_128"
            if output_format != alternative:
                log("  Music format rejected; retrying at 128 kbps")
                output_format = alternative
                url = _music_url(output_format)
                response = _post_with_retry(
                    url,
                    headers=headers,
                    payload=payload,
                    timeout=300,
                )
    if response.status_code != 200:
        log(f"  Eleven Music unavailable ({_api_error(response)}); using bundled theme.")
        destination, theme_source = ensure_bundled_music(config, destination)
        return destination, "bundled", False, theme_source

    _write_audio_response(response, destination)
    return destination, "elevenlabs", True, None


def mix_voice_and_music(
    voice_path: Path,
    music_path: Optional[Path],
    output_wav: Path,
    config: Dict[str, Any],
) -> float:
    require_audio_tools()
    mix = config["mix"]
    sample_rate = int(mix.get("sample_rate", 48000))
    channels = int(mix.get("channels", 2))
    delay_ms = int(mix.get("voice_delay_ms", 600))
    tail = float(mix.get("tail_seconds", 2.0))
    voice_gain = float(mix.get("voice_gain_db", 0.0))
    music_gain = float(mix.get("music_gain_db", -14.0))
    duck = mix.get("ducking") or {}
    loudness = mix.get("loudness") or {}
    fade_in = float(mix.get("fade_in_seconds", 1.5))
    fade_out = float(mix.get("fade_out_seconds", 3.0))

    voice_duration = ffprobe_duration(voice_path)
    total = max(5.0, voice_duration + delay_ms / 1000.0 + tail)
    fade_out_start = max(0.0, total - fade_out)

    if music_path and music_path.exists():
        filter_complex = (
            f"[0:a]aresample={sample_rate},"
            f"aformat=sample_fmts=fltp:sample_rates={sample_rate}:channel_layouts=stereo,"
            f"volume={voice_gain}dB,adelay={delay_ms}|{delay_ms},"
            f"apad=whole_dur={total:.3f}[voice0];"
            f"[voice0]asplit=2[voice][sc];"
            f"[1:a]aresample={sample_rate},"
            f"aformat=sample_fmts=fltp:sample_rates={sample_rate}:channel_layouts=stereo,"
            f"volume={music_gain}dB,atrim=0:{total:.3f},asetpts=PTS-STARTPTS[music];"
            f"[music][sc]sidechaincompress="
            f"threshold={float(duck.get('threshold', 0.03))}:"
            f"ratio={float(duck.get('ratio', 12))}:"
            f"attack={float(duck.get('attack_ms', 80))}:"
            f"release={float(duck.get('release_ms', 500))}:"
            f"makeup={float(duck.get('makeup', 1.0))}[ducked];"
            f"[ducked][voice]amix=inputs=2:duration=longest:normalize=0,"
            f"loudnorm=I={float(loudness.get('target_lufs', -16.0))}:"
            f"TP={float(loudness.get('true_peak_db', -1.5))}:"
            f"LRA={float(loudness.get('lra', 11.0))},"
            f"afade=t=in:st=0:d={fade_in},"
            f"afade=t=out:st={fade_out_start:.3f}:d={fade_out}[out]"
        )
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(voice_path),
            "-stream_loop",
            "-1",
            "-i",
            str(music_path),
            "-filter_complex",
            filter_complex,
            "-map",
            "[out]",
            "-t",
            f"{total:.3f}",
            "-ar",
            str(sample_rate),
            "-ac",
            str(channels),
            "-c:a",
            "pcm_s24le",
            str(output_wav),
        ]
    else:
        filter_complex = (
            f"[0:a]aresample={sample_rate},"
            f"aformat=sample_fmts=fltp:sample_rates={sample_rate}:channel_layouts=stereo,"
            f"volume={voice_gain}dB,adelay={delay_ms}|{delay_ms},"
            f"apad=whole_dur={total:.3f},"
            f"loudnorm=I={float(loudness.get('target_lufs', -16.0))}:"
            f"TP={float(loudness.get('true_peak_db', -1.5))}:"
            f"LRA={float(loudness.get('lra', 11.0))},"
            f"afade=t=in:st=0:d={fade_in},"
            f"afade=t=out:st={fade_out_start:.3f}:d={fade_out}[out]"
        )
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(voice_path),
            "-filter_complex",
            filter_complex,
            "-map",
            "[out]",
            "-t",
            f"{total:.3f}",
            "-ar",
            str(sample_rate),
            "-ac",
            str(channels),
            "-c:a",
            "pcm_s24le",
            str(output_wav),
        ]
    _run(cmd, timeout=300)
    return ffprobe_duration(output_wav)


def encode_mp3(wav_path: Path, mp3_path: Path, bitrate: str = "320k") -> None:
    _run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(wav_path),
            "-c:a",
            "libmp3lame",
            "-b:a",
            bitrate,
            "-metadata",
            "title=The Africa Startup Ledger",
            "-metadata",
            "artist=The Africa Startup Ledger",
            str(mp3_path),
        ],
        timeout=180,
    )


def update_sheet_audio(
    record: Dict[str, Any],
    output_dir: Path,
    metadata: Dict[str, Any],
) -> bool:
    """Write the finished audio path/status back to shorts_scripts.

    Matching is deliberately conservative: Deal ID first, then an exact script
    match, then a case-insensitive startup-name match. This avoids updating a
    different funding round for the same company.
    """
    from scripts.pipeline_io import ensure_columns, get_client

    client, sheet_id = get_client()
    spreadsheet = client.open_by_key(sheet_id)
    worksheet = spreadsheet.worksheet("shorts_scripts")
    headers = ensure_columns(worksheet, AUDIO_COLUMNS)
    rows = worksheet.get_all_records()

    deal_id = str(record.get("deal_id") or "").strip()
    name = str(record.get("name") or "").strip().lower()
    text = str(record.get("text") or "").strip()

    match_row: Optional[int] = None
    if deal_id:
        for index, row in enumerate(rows):
            if str(row.get("Deal ID") or "").strip() == deal_id:
                match_row = index + 2
                break
    if match_row is None and text:
        for index, row in enumerate(rows):
            if str(row.get("Voiceover Script") or "").strip() == text:
                match_row = index + 2
                break
    if match_row is None and name:
        for index, row in enumerate(rows):
            if str(row.get("Startup") or "").strip().lower() == name:
                match_row = index + 2
                break
    if match_row is None:
        return False

    updates = {
        "Audio Path": _display_path(output_dir / "mix.mp3"),
        "Audio Status": "ready",
        "Audio Generated At": metadata.get("generated_at") or "",
    }
    for column, value in updates.items():
        if column in headers:
            worksheet.update_cell(match_row, headers.index(column) + 1, value)
    return True


def local_command_tts(
    text: str,
    config: Dict[str, Any],
    work_dir: Path,
    *,
    dry_run: bool = False,
) -> Tuple[Path, str, List[str]]:
    clean_text = prepare_tts_text(text)
    command = str((config.get("local") or {}).get("command") or "").strip()
    if dry_run:
        log(f"  [plan] local command provider: {command or '<unset>'}")
        return work_dir / "voice.wav", clean_text, [clean_text]
    if not command:
        raise VoiceoverError(
            "provider is not elevenlabs, but local.command is empty. Add a "
            "command template to config/audio.yaml. See docs/VOICE_AND_MUSIC.md."
        )
    require_audio_tools()
    text_file = work_dir / "script.txt"
    text_file.write_text(clean_text, encoding="utf-8")
    raw_output = work_dir / "local-voice-output.wav"
    reference = str((config.get("local") or {}).get("reference_audio") or "")
    rendered = command.format(
        text_file=str(text_file),
        output_file=str(raw_output),
        reference_audio=reference,
        voice_id=str(config["voice"].get("voice_id") or ""),
        text=clean_text,
    )
    try:
        subprocess.run(
            rendered,
            shell=True,
            check=True,
            timeout=int((config.get("local") or {}).get("timeout_seconds", 600)),
        )
    except subprocess.CalledProcessError as exc:
        raise VoiceoverError(f"Local TTS command failed with exit {exc.returncode}.") from exc
    if not raw_output.exists():
        raise VoiceoverError(
            "Local TTS command finished but did not write the expected output file."
        )
    voice_wav = work_dir / "voice.wav"
    _run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(raw_output),
            "-ar",
            str(config["mix"].get("sample_rate", 48000)),
            "-ac",
            "1",
            "-c:a",
            "pcm_s24le",
            str(voice_wav),
        ],
        timeout=180,
    )
    return voice_wav, clean_text, [clean_text]


def process_record(record: Dict[str, Any], config: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    output_dir = resolve_path(args.output_dir or config["outputs"].get("directory") or "output/audio")
    output_dir = output_dir / record["slug"]
    if args.only_missing and not args.force and (output_dir / "mix.mp3").exists():
        log(f"Skipping existing mix: {output_dir / 'mix.mp3'}")
        return {"slug": record["slug"], "skipped": True}
    output_dir.mkdir(parents=True, exist_ok=True)

    if args.dry_run:
        log(f"[dry-run] {record['name']} -> {output_dir}")
        if str(config.get("provider", "elevenlabs")).lower() == "elevenlabs":
            elevenlabs_tts(record["text"], config, output_dir, dry_run=True)
        else:
            local_command_tts(record["text"], config, output_dir, dry_run=True)
        estimate = estimate_duration_seconds(prepare_tts_text(record["text"]))
        eleven_music(estimate, config, output_dir, dry_run=True)
        return {"slug": record["slug"], "dry_run": True, "output_dir": str(output_dir)}

    with tempfile.TemporaryDirectory(prefix=f"voiceover-{record['slug']}-") as temp:
        work_dir = Path(temp)
        provider = str(args.provider or config.get("provider") or "elevenlabs").lower()
        if provider in {"elevenlabs", "eleven"}:
            voice_wav, clean_text, chunks = elevenlabs_tts(record["text"], config, work_dir)
        elif provider in {"local", "command", "chatterbox", "openvoice", "zonos", "cosyvoice"}:
            if provider != "local" and provider != "command":
                config.setdefault("local", {})["provider"] = provider
            voice_wav, clean_text, chunks = local_command_tts(record["text"], config, work_dir)
        else:
            raise VoiceoverError(f"Unknown TTS provider: {provider}")

        voice_duration = ffprobe_duration(voice_wav)
        music_path: Optional[Path] = None
        music_provider = "none"
        generated_music = False
        theme_source: Optional[Path] = None
        if args.no_music:
            music_provider = "none"
        elif args.music_file:
            music_path = output_dir / "music.mp3"
            shutil.copy2(resolve_path(args.music_file), music_path)
            music_provider = "file"
        else:
            music_path, music_provider, generated_music, theme_source = eleven_music(
                voice_duration, config, work_dir
            )
            if theme_source:
                log(
                    f"  Music bed: {theme_source.name} "
                    f"(sha256 {_file_sha256(theme_source)[:12]})"
                )
            if music_path and music_path.exists():
                shutil.copy2(music_path, output_dir / "music.mp3")
                music_path = output_dir / "music.mp3"

        mix_wav = output_dir / "mix.wav"
        mix_duration = mix_voice_and_music(voice_wav, music_path, mix_wav, config)
        if config["outputs"].get("mp3", True):
            encode_mp3(
                mix_wav,
                output_dir / "mix.mp3",
                bitrate=str(config["outputs"].get("mp3_bitrate") or "320k"),
            )
        if config["outputs"].get("keep_stems", True):
            shutil.copy2(voice_wav, output_dir / "voice.wav")
            stem_music = output_dir / "music.mp3"
            if music_path and music_path.exists() and music_path.resolve() != stem_music.resolve():
                shutil.copy2(music_path, stem_music)

        script_txt = output_dir / "script.txt"
        script_txt.write_text(
            str(record.get("text") or "").strip() + "\n",
            encoding="utf-8",
        )

        metadata = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "slug": record["slug"],
            "name": record.get("name"),
            "deal_id": record.get("deal_id"),
            "title": record.get("title"),
            "source": record.get("source"),
            "script_sha256": hashlib.sha256(record["text"].encode("utf-8")).hexdigest(),
            "clean_text": clean_text,
            "tts": {
                "provider": provider,
                "voice_id": config["voice"].get("voice_id"),
                "model_id": config["voice"].get("model_id"),
                "chunks": len(chunks),
                "voice_duration_seconds": round(voice_duration, 3),
            },
            "music": {
                "provider": music_provider,
                "generated": generated_music,
                "path": _display_path(output_dir / "music.mp3")
                if (output_dir / "music.mp3").exists()
                else None,
                "theme_source": _display_path(theme_source) if theme_source else None,
                "theme_sha256": _file_sha256(theme_source) if theme_source else None,
            },
            "mix": {
                "duration_seconds": round(mix_duration, 3),
                "target_lufs": config["mix"]["loudness"].get("target_lufs"),
                "sample_rate": config["mix"].get("sample_rate"),
                "voice_gain_db": config["mix"].get("voice_gain_db"),
                "music_gain_db": config["mix"].get("music_gain_db"),
            },
            "files": {
                "script_txt": _display_path(script_txt),
                "mix_wav": _display_path(output_dir / "mix.wav"),
                "mix_mp3": _display_path(output_dir / "mix.mp3")
                if (output_dir / "mix.mp3").exists()
                else None,
                "voice_wav": _display_path(output_dir / "voice.wav")
                if (output_dir / "voice.wav").exists()
                else None,
            },
        }
        (output_dir / "metadata.json").write_text(
            json.dumps(metadata, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        if getattr(args, "update_sheet", False):
            try:
                if update_sheet_audio(record, output_dir, metadata):
                    log("  Updated shorts_scripts audio columns.")
                else:
                    log("  No matching shorts_scripts row for the audio status.")
            except Exception as exc:
                log(f"  Could not update shorts_scripts: {exc}")
        log(
            f"Ready: {output_dir / 'mix.mp3'} "
            f"({mix_duration:.1f}s, voice {voice_duration:.1f}s, music {music_provider})"
        )
        return metadata


def list_voices(config: Dict[str, Any]) -> int:
    api_key = config.get("_api_key") or ""
    if not api_key:
        raise VoiceoverError("ELEVENLABS_API_KEY is required for --list-voices.")
    response = requests.get(
        f"{ELEVENLABS_API}/v1/voices",
        headers={"xi-api-key": api_key, "Accept": "application/json"},
        timeout=60,
    )
    if response.status_code != 200:
        raise VoiceoverError(f"Could not list voices: {_api_error(response)}")
    voices = (response.json() or {}).get("voices") or []
    for voice in voices:
        labels = voice.get("labels") or {}
        label_text = ", ".join(f"{key}={value}" for key, value in sorted(labels.items()))
        print(
            f"{voice.get('voice_id', '')}\t{voice.get('name', '')}\t"
            f"{voice.get('category', '')}\t{label_text}"
        )
    log(f"{len(voices)} voices")
    return 0


def check_environment(config: Dict[str, Any]) -> int:
    log(f"Config: {CONFIG_PATH}")
    log(f"TTS provider: {config.get('provider')}")
    log(f"Voice ID: {config['voice'].get('voice_id') or '<unset>'}")
    log(f"TTS model: {config['voice'].get('model_id')}")
    log(f"Music provider: {config['music'].get('provider')}")
    log(f"Music gain: {config['mix'].get('music_gain_db')} dB")
    fallback = _fallback_music_path(config)
    log(f"Bundled theme: {fallback} ({'found' if fallback.exists() else 'MISSING'})")
    for binary in ("ffmpeg", "ffprobe"):
        log(f"{binary}: {shutil.which(binary) or 'MISSING'}")
    key_status = "set" if config.get("_api_key") else "not set"
    log(f"ELEVENLABS_API_KEY: {key_status}")
    if not config.get("_api_key"):
        log("  Real ElevenLabs generation will be unavailable until the key is set.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate a voiceover and mix it with a music bed.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    source = parser.add_argument_group("script source")
    source.add_argument("--text", help="Script text for a single voiceover.")
    source.add_argument("--text-file", help="Path to a UTF-8 script file.")
    source.add_argument("--input-json", help="JSON script output or list of scripts.")
    source.add_argument("--from-sheet", action="store_true", help="Read shorts_scripts.")
    source.add_argument("--name", help="Output name for a single script.")
    source.add_argument("--limit", type=int, default=1, help="Maximum records (default: 1).")
    source.add_argument("--all", action="store_true", help="Process every matching record.")
    source.add_argument("--only-missing", action="store_true", help="Skip records with mix.mp3.")
    source.add_argument(
        "--force",
        action="store_true",
        help="Re-render records the sheet marks as ready, and overwrite existing mixes.",
    )
    source.add_argument(
        "--only",
        help="Comma-separated startup names or slugs to render.",
    )

    audio = parser.add_argument_group("audio overrides")
    audio.add_argument("--provider", help="elevenlabs, local, or command.")
    audio.add_argument("--voice-id", help="Override voice.voice_id.")
    audio.add_argument("--music-provider", choices=["elevenlabs", "bundled", "none"])
    audio.add_argument("--music-file", help="Use this music file instead of generating one.")
    audio.add_argument("--no-music", action="store_true", help="Export voice-only audio.")
    audio.add_argument("--output-dir", help="Override outputs.directory.")
    audio.add_argument("--config", help="Alternative audio YAML config path.")
    audio.add_argument(
        "--update-sheet",
        action="store_true",
        help="Write Audio Path/Status/Generated At back to shorts_scripts.",
    )

    actions = parser.add_argument_group("actions")
    actions.add_argument("--dry-run", action="store_true", help="Plan without calling APIs.")
    actions.add_argument("--list-voices", action="store_true", help="List ElevenLabs voices.")
    actions.add_argument("--check", action="store_true", help="Check config and tools.")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    config = load_config(args.config)
    if args.voice_id:
        config["voice"]["voice_id"] = args.voice_id
    if args.provider:
        config["provider"] = args.provider
    if args.music_provider:
        config["music"]["provider"] = args.music_provider
    if args.no_music:
        config["music"]["provider"] = "none"

    try:
        if args.check:
            return check_environment(config)
        if args.list_voices:
            return list_voices(config)
        if not any((args.text, args.text_file, args.input_json, args.from_sheet)):
            parser.error("Choose a script source: --text, --text-file, --input-json, or --from-sheet.")
        records = load_records(args)
        if args.only_missing and not args.force:
            output_root = resolve_path(
                args.output_dir or config["outputs"].get("directory") or "output/audio"
            )
            records = [
                record
                for record in records
                if not (output_root / record["slug"] / "mix.mp3").exists()
            ]
        if not records:
            log("Nothing to do.")
            return 0

        failures = 0
        for index, record in enumerate(records, start=1):
            log(f"[{index}/{len(records)}] {record.get('name') or record['slug']}")
            try:
                process_record(record, config, args)
            except VoiceoverError as exc:
                failures += 1
                log(f"ERROR: {exc}")
        return 1 if failures else 0
    except VoiceoverError as exc:
        log(f"ERROR: {exc}")
        return 1
    except KeyboardInterrupt:
        log("Interrupted.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
