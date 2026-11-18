#!/usr/bin/env python3
"""Tests for the rclone MEGA upload helper."""
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import upload_mega


class TotpTests(unittest.TestCase):
    def test_rfc_6238_vectors(self):
        secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        self.assertEqual(
            upload_mega.generate_totp(secret, timestamp=59, digits=8),
            "94287082",
        )
        self.assertEqual(
            upload_mega.generate_totp(secret, timestamp=59, digits=6),
            "287082",
        )

    def test_spaces_and_hyphens_are_ignored(self):
        secret = "GEZD GNBV-GY3T QOJQ GEZD GNBV GY3T QOJQ"
        self.assertEqual(
            upload_mega.generate_totp(secret, timestamp=59),
            "287082",
        )

    def test_invalid_secret_is_rejected(self):
        with self.assertRaises(upload_mega.MegaUploadError):
            upload_mega.generate_totp("not-base32!")


class RemoteTargetTests(unittest.TestCase):
    def test_adds_prefix_and_date_subfolder(self):
        self.assertEqual(
            upload_mega.remote_target("AfricaStartupLedger/audio", "2026-11-09"),
            "mega:AfricaStartupLedger/audio/2026-11-09",
        )

    def test_normalises_existing_prefix_and_slashes(self):
        self.assertEqual(
            upload_mega.remote_target("mega:/AfricaStartupLedger/audio/", "/test/"),
            "mega:AfricaStartupLedger/audio/test",
        )

    def test_empty_subfolder_keeps_base(self):
        self.assertEqual(
            upload_mega.remote_target("AfricaStartupLedger/audio", ""),
            "mega:AfricaStartupLedger/audio",
        )


class UploadFileTests(unittest.TestCase):
    def test_finds_only_requested_outputs(self):
        with tempfile.TemporaryDirectory(prefix="mega-upload-test-") as temp:
            root = Path(temp)
            slug = root / "company-1234"
            slug.mkdir()
            for name in ("script.txt", "voice.wav", "mix.wav", "mix.mp3", "metadata.json"):
                (slug / name).write_text("x", encoding="utf-8")
            (slug / "music.mp3").write_text("x", encoding="utf-8")
            (slug / "notes.md").write_text("x", encoding="utf-8")

            files = upload_mega.find_upload_files(
                root, upload_mega.DEFAULT_INCLUDE
            )
            self.assertEqual(
                [path.name for path in files],
                ["metadata.json", "mix.mp3", "mix.wav", "script.txt", "voice.wav"],
            )

    def test_single_file_source(self):
        with tempfile.TemporaryDirectory(prefix="mega-upload-test-") as temp:
            source = Path(temp) / "mix.mp3"
            source.write_text("x", encoding="utf-8")
            self.assertEqual(
                upload_mega.find_upload_files(source, upload_mega.DEFAULT_INCLUDE),
                [source],
            )


class CommandTests(unittest.TestCase):
    def test_copy_command_includes_defaults_and_safety_flags(self):
        command = upload_mega.build_copy_command(
            "rclone",
            Path("/tmp/audio"),
            "mega:AfricaStartupLedger/audio/2026-11-09",
            upload_mega.DEFAULT_INCLUDE,
        )
        joined = " ".join(command)
        self.assertEqual(command[0:2], ["rclone", "copy"])
        self.assertIn("--include script.txt", joined)
        self.assertIn("--include mix.mp3", joined)
        self.assertIn("--ignore-existing", command)
        self.assertIn("--config /dev/null", joined)

    def test_no_ignore_existing_removes_flag(self):
        command = upload_mega.build_copy_command(
            "rclone",
            Path("/tmp/audio"),
            "mega:audio",
            upload_mega.DEFAULT_INCLUDE,
            ignore_existing=False,
        )
        self.assertNotIn("--ignore-existing", command)


class EnvironmentTests(unittest.TestCase):
    def test_plain_password_is_obscured_and_removed_from_child_env(self):
        base_env = {
            "PATH": "/usr/bin",
            "MEGA_EMAIL": "me@example.com",
            "MEGA_PASSWORD": "plain-secret",
            "MEGA_2FA_SECRET": "BASE32SECRET",
        }
        with mock.patch.object(
            upload_mega, "obscure_password", return_value="OBSCURED"
        ) as obscure:
            env = upload_mega.build_rclone_env(
                "me@example.com",
                password="plain-secret",
                base_env=base_env,
            )
        obscure.assert_called_once_with("plain-secret")
        self.assertEqual(env["RCLONE_CONFIG_MEGA_TYPE"], "mega")
        self.assertEqual(env["RCLONE_CONFIG_MEGA_USER"], "me@example.com")
        self.assertEqual(env["RCLONE_CONFIG_MEGA_PASS"], "OBSCURED")
        self.assertNotIn("MEGA_PASSWORD", env)
        self.assertNotIn("MEGA_PASSWORD_OBSCURED", env)
        self.assertNotIn("MEGA_2FA_SECRET", env)

    def test_preobscured_password_does_not_call_obscure(self):
        with mock.patch.object(upload_mega, "obscure_password") as obscure:
            env = upload_mega.build_rclone_env(
                "me@example.com",
                password_obscured="ALREADY_OBSCURED",
                base_env={},
            )
        obscure.assert_not_called()
        self.assertEqual(env["RCLONE_CONFIG_MEGA_PASS"], "ALREADY_OBSCURED")

    def test_plain_password_wins_over_mismatched_obscured_value(self):
        output = StringIO()
        with mock.patch.object(
            upload_mega, "obscure_password", return_value="RUNTIME"
        ) as obscure, redirect_stdout(output):
            env = upload_mega.build_rclone_env(
                "me@example.com",
                password="plain-secret",
                password_obscured="plain-secret",
                base_env={},
            )
        obscure.assert_called_once_with("plain-secret")
        self.assertEqual(env["RCLONE_CONFIG_MEGA_PASS"], "RUNTIME")
        self.assertIn("does not match MEGA_PASSWORD", output.getvalue())

    def test_plain_password_wins_over_matching_obscured_value(self):
        output = StringIO()
        with mock.patch.object(
            upload_mega, "obscure_password", return_value="RUNTIME"
        ), redirect_stdout(output):
            env = upload_mega.build_rclone_env(
                "me@example.com",
                password="plain-secret",
                password_obscured="RUNTIME",
                base_env={},
            )
        self.assertEqual(env["RCLONE_CONFIG_MEGA_PASS"], "RUNTIME")
        self.assertNotIn("does not match", output.getvalue())

    def test_twofa_is_optional(self):
        env = upload_mega.build_rclone_env(
            "me@example.com",
            password_obscured="OBSCURED",
            twofa="123456",
            base_env={},
        )
        self.assertEqual(env["RCLONE_CONFIG_MEGA_2FA"], "123456")
        env_without = upload_mega.build_rclone_env(
            "me@example.com",
            password_obscured="OBSCURED",
            base_env={"RCLONE_CONFIG_MEGA_2FA": "stale"},
        )
        self.assertNotIn("RCLONE_CONFIG_MEGA_2FA", env_without)

    def test_missing_credentials_are_rejected(self):
        with self.assertRaises(upload_mega.MegaUploadError):
            upload_mega.build_rclone_env("", password_obscured="OBSCURED", base_env={})
        with self.assertRaises(upload_mega.MegaUploadError):
            upload_mega.build_rclone_env(
                "me@example.com",
                password="",
                password_obscured="",
                base_env={},
            )


class MainTests(unittest.TestCase):
    def test_dry_run_needs_no_credentials(self):
        with tempfile.TemporaryDirectory(prefix="mega-upload-test-") as temp:
            root = Path(temp)
            (root / "slug").mkdir()
            (root / "slug" / "mix.mp3").write_text("x", encoding="utf-8")
            output = StringIO()
            with redirect_stdout(output):
                code = upload_mega.main(
                    [
                        "--source",
                        str(root),
                        "--remote",
                        "AfricaStartupLedger/audio",
                        "--subfolder",
                        "test",
                        "--dry-run",
                    ]
                )
        self.assertEqual(code, 0)
        text = output.getvalue()
        self.assertIn("mega:AfricaStartupLedger/audio/test", text)
        self.assertIn("--include mix.mp3", text)

    def test_missing_source_returns_error(self):
        output = StringIO()
        with redirect_stdout(output):
            code = upload_mega.main(
                ["--source", "/tmp/does-not-exist-ledger-audio", "--dry-run"]
            )
        self.assertEqual(code, 1)
        self.assertIn("Source not found", output.getvalue())

    def test_run_upload_executes_one_copy_with_obscured_env(self):
        with tempfile.TemporaryDirectory(prefix="mega-upload-test-") as temp:
            root = Path(temp)
            (root / "slug").mkdir()
            (root / "slug" / "mix.mp3").write_text("x", encoding="utf-8")
            output = StringIO()
            with mock.patch.dict(
                os.environ,
                {"MEGA_EMAIL": "me@example.com", "MEGA_PASSWORD": "secret"},
                clear=False,
            ), mock.patch.object(
                upload_mega, "rclone_binary", return_value="/usr/bin/rclone"
            ), mock.patch.object(
                upload_mega,
                "build_rclone_env",
                return_value={"RCLONE_CONFIG_MEGA_TYPE": "mega"},
            ) as build_env, mock.patch.object(
                upload_mega.subprocess, "run"
            ) as run:
                run.return_value = subprocess.CompletedProcess(
                    args=[], returncode=0
                )
                with redirect_stdout(output):
                    code = upload_mega.main(
                        [
                            "--source",
                            str(root),
                            "--remote",
                            "AfricaStartupLedger/audio",
                            "--subfolder",
                            "test",
                        ]
                    )

        self.assertEqual(code, 0)
        run.assert_called_once()
        command = run.call_args.args[0]
        self.assertEqual(command[0], "/usr/bin/rclone")
        self.assertIn("mega:AfricaStartupLedger/audio/test", command)
        self.assertNotIn("secret", " ".join(command))
        build_env.assert_called_once()

    def test_totp_secret_is_used_for_upload(self):
        with tempfile.TemporaryDirectory(prefix="mega-upload-test-") as temp:
            root = Path(temp)
            (root / "slug").mkdir()
            (root / "slug" / "mix.mp3").write_text("x", encoding="utf-8")
            output = StringIO()
            with mock.patch.dict(
                os.environ,
                {
                    "MEGA_EMAIL": "me@example.com",
                    "MEGA_PASSWORD": "secret",
                    "MEGA_2FA": "",
                    "MEGA_2FA_SECRET": "BASE32SECRET",
                },
                clear=False,
            ), mock.patch.object(
                upload_mega, "rclone_binary", return_value="/usr/bin/rclone"
            ), mock.patch.object(
                upload_mega, "generate_totp", return_value="654321"
            ) as totp, mock.patch.object(
                upload_mega,
                "build_rclone_env",
                return_value={"RCLONE_CONFIG_MEGA_TYPE": "mega"},
            ) as build_env, mock.patch.object(
                upload_mega.subprocess, "run"
            ) as run:
                run.return_value = subprocess.CompletedProcess(
                    args=[], returncode=0
                )
                with redirect_stdout(output):
                    code = upload_mega.main(
                        [
                            "--source",
                            str(root),
                            "--remote",
                            "AfricaStartupLedger/audio",
                            "--subfolder",
                            "test",
                        ]
                    )

        self.assertEqual(code, 0)
        build_env.assert_called_once()
        totp.assert_called_once_with("BASE32SECRET")
        self.assertEqual(
            run.call_args.kwargs["env"]["RCLONE_CONFIG_MEGA_2FA"],
            "654321",
        )

    def test_check_reports_status_without_secrets(self):
        with tempfile.TemporaryDirectory(prefix="mega-upload-test-") as temp:
            output = StringIO()
            with redirect_stdout(output):
                code = upload_mega.main(["--source", temp, "--check"])
        self.assertEqual(code, 0)
        text = output.getvalue()
        self.assertIn("Destination:", text)
        self.assertIn("MEGA_PASSWORD: not set", text)

    def test_list_dry_run_prints_lsf_command(self):
        output = StringIO()
        with redirect_stdout(output):
            code = upload_mega.main(["--list", "--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("rclone lsf", output.getvalue())
        self.assertIn("--dirs-only", output.getvalue())

    def test_delete_requires_a_subfolder(self):
        output = StringIO()
        with redirect_stdout(output):
            code = upload_mega.main(["--delete", "--dry-run"])
        self.assertEqual(code, 1)
        self.assertIn("--subfolder", output.getvalue())

    def test_delete_dry_run_prints_purge_command(self):
        output = StringIO()
        with redirect_stdout(output):
            code = upload_mega.main(
                ["--delete", "--subfolder", "minicor-old", "--dry-run"]
            )
        self.assertEqual(code, 0)
        text = output.getvalue()
        self.assertIn("rclone purge", text)
        self.assertIn("minicor-old", text)


if __name__ == "__main__":
    unittest.main()
