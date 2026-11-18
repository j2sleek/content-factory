#!/usr/bin/env python3
"""Tests for the voice/music pipeline boundaries that do not call ElevenLabs."""
import argparse
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.voiceover import (
    _fallback_music_path,
    _music_target_seconds,
    _music_url,
    _record_slug,
    _tts_url,
    ensure_bundled_music,
    ffprobe_duration,
    load_config,
    load_records,
    process_record,
)


class VoiceoverConfigTests(unittest.TestCase):
    def test_urls_include_output_format(self):
        self.assertEqual(
            _tts_url("voice_123", "mp3_44100_192"),
            "https://api.elevenlabs.io/v1/text-to-speech/voice_123?output_format=mp3_44100_192",
        )
        self.assertEqual(
            _music_url("mp3_44100_128"),
            "https://api.elevenlabs.io/v1/music?output_format=mp3_44100_128",
        )

    def test_environment_overrides(self):
        with mock.patch.dict(
            os.environ,
            {
                "ELEVENLABS_API_KEY": "test-key",
                "ELEVENLABS_VOICE_ID": "test-voice",
                "ELEVENLABS_TTS_MODEL": "eleven_v4",
                "ELEVENLABS_MUSIC_PROVIDER": "bundled",
                "AUDIO_MUSIC_GAIN_DB": "-8.5",
            },
            clear=False,
        ):
            config = load_config()
        self.assertEqual(config["_api_key"], "test-key")
        self.assertEqual(config["voice"]["voice_id"], "test-voice")
        self.assertEqual(config["voice"]["model_id"], "eleven_v4")
        self.assertEqual(config["music"]["provider"], "bundled")
        self.assertEqual(config["mix"]["music_gain_db"], -8.5)

    def test_committed_config_defaults_to_bundled_music(self):
        with mock.patch.dict(
            os.environ,
            {"ELEVENLABS_MUSIC_PROVIDER": ""},
            clear=False,
        ):
            config = load_config()
        self.assertEqual(config["music"]["provider"], "bundled")
        # Use the configured path so the theme can be replaced without editing
        # the test.
        theme = _fallback_music_path(config)
        self.assertTrue(theme.exists(), theme)

    def test_default_music_gain_is_audible(self):
        with mock.patch.dict(os.environ, {"AUDIO_MUSIC_GAIN_DB": ""}, clear=False):
            config = load_config()
        self.assertEqual(config["mix"]["music_gain_db"], -14.0)

    def test_missing_active_theme_falls_back_to_original(self):
        with tempfile.TemporaryDirectory(prefix="voiceover-theme-") as temp:
            config = load_config()
            config["music"]["fallback_file"] = str(Path(temp) / "missing-theme.mp3")
            destination = Path(temp) / "music.mp3"
            with mock.patch("scripts.voiceover.log") as log:
                result, source = ensure_bundled_music(config, destination)
            self.assertEqual(result, destination)
            original = Path("assets/audio/ledger-theme-96s.mp3").resolve()
            self.assertEqual(source.resolve(), original)
            self.assertEqual(destination.read_bytes(), original.read_bytes())
            self.assertIn("using ledger-theme-96s.mp3", log.call_args.args[0])

    def test_slug_is_stable(self):
        record = {"name": "M-KOPA", "deal_id": "deal-42", "text": "A script."}
        first = _record_slug(record)
        second = _record_slug(record)
        self.assertEqual(first, second)
        self.assertTrue(first.startswith("m-kopa-"))

    def test_music_target_accounts_for_delay_and_tail(self):
        config = load_config()
        target = _music_target_seconds(90.0, config)
        self.assertGreaterEqual(target, 94.0)
        self.assertLessEqual(target, 600.0)


class LoadRecordsTests(unittest.TestCase):
    def _args(self, **overrides):
        values = {
            "text": None,
            "text_file": None,
            "input_json": None,
            "from_sheet": True,
            "name": None,
            "only": None,
            "force": False,
            "limit": 1,
            "all": False,
        }
        values.update(overrides)
        return argparse.Namespace(**values)

    def _rows(self):
        return [
            {
                "Startup": "Minicor",
                "Deal ID": "deal-1",
                "Voiceover Script": "A" * 80,
                "Audio Status": "ready",
            },
            {
                "Startup": "OmniRetail",
                "Deal ID": "deal-2",
                "Voiceover Script": "B" * 80,
                "Audio Status": "ready",
            },
        ]

    def test_ready_rows_are_skipped_without_force(self):
        with mock.patch("scripts.pipeline_io.read_sheet", return_value=self._rows()):
            with self.assertRaises(Exception):
                load_records(self._args())

    def test_force_includes_ready_rows(self):
        with mock.patch("scripts.pipeline_io.read_sheet", return_value=self._rows()):
            records = load_records(self._args(force=True, limit=2))
        self.assertEqual({r["name"] for r in records}, {"Minicor", "OmniRetail"})

    def test_only_filters_by_name_before_limit(self):
        with mock.patch("scripts.pipeline_io.read_sheet", return_value=self._rows()):
            records = load_records(
                self._args(force=True, only="omniretail", limit=1)
            )
        self.assertEqual([r["name"] for r in records], ["OmniRetail"])
        self.assertTrue(records[0]["slug"].startswith("omniretail-"))

    def test_only_accepts_slugs(self):
        slug = _record_slug(
            {"name": "Minicor", "deal_id": "deal-1", "text": "A" * 80}
        )
        with mock.patch("scripts.pipeline_io.read_sheet", return_value=self._rows()):
            records = load_records(self._args(force=True, only=slug, limit=1))
        self.assertEqual([r["name"] for r in records], ["Minicor"])


@unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"),
    "ffmpeg and ffprobe are required for the integration test",
)
class VoiceoverIntegrationTests(unittest.TestCase):
    def test_local_command_pipeline_produces_mix_and_metadata(self):
        with tempfile.TemporaryDirectory(prefix="voiceover-test-") as temp:
            config = load_config()
            config["outputs"]["directory"] = temp
            config["outputs"]["keep_stems"] = True
            config["music"]["provider"] = "bundled"
            config["local"]["command"] = (
                'ffmpeg -hide_banner -loglevel error -y -f lavfi '
                '-i "sine=frequency=220:sample_rate=48000:duration=2" '
                "-c:a pcm_s24le {output_file}"
            )
            record = {
                "text": (
                    "This is a short deterministic test of the local voiceover "
                    "command and the music mixer."
                ),
                "name": "Test Company",
                "deal_id": "test-1",
                "slug": "test-company",
                "source": "test",
            }
            args = argparse.Namespace(
                provider="local",
                output_dir=temp,
                only_missing=False,
                force=False,
                dry_run=False,
                no_music=False,
                music_file=None,
            )
            process_record(record, config, args)

            out_dir = Path(temp) / "test-company"
            for filename in (
                "script.txt",
                "voice.wav",
                "music.mp3",
                "mix.wav",
                "mix.mp3",
                "metadata.json",
            ):
                self.assertTrue((out_dir / filename).exists(), filename)
            self.assertIn("short deterministic test", (out_dir / "script.txt").read_text())
            self.assertGreater(ffprobe_duration(out_dir / "mix.wav"), 2.0)
            metadata = json.loads((out_dir / "metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(metadata["music"]["provider"], "bundled")
            self.assertEqual(metadata["tts"]["provider"], "local")
            self.assertEqual(metadata["mix"]["music_gain_db"], -14.0)
            self.assertTrue(
                metadata["music"]["theme_source"].endswith("ledger-theme-miromax-loop.mp3")
            )
            self.assertEqual(len(metadata["music"]["theme_sha256"]), 64)
            self.assertTrue(metadata["files"]["mix_mp3"])
            self.assertTrue(metadata["files"]["script_txt"])


if __name__ == "__main__":
    unittest.main()
