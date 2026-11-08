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
    _music_target_seconds,
    _music_url,
    _record_slug,
    _tts_url,
    ffprobe_duration,
    load_config,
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
            },
            clear=False,
        ):
            config = load_config()
        self.assertEqual(config["_api_key"], "test-key")
        self.assertEqual(config["voice"]["voice_id"], "test-voice")
        self.assertEqual(config["voice"]["model_id"], "eleven_v4")
        self.assertEqual(config["music"]["provider"], "bundled")

    def test_committed_config_defaults_to_bundled_music(self):
        with mock.patch.dict(
            os.environ,
            {"ELEVENLABS_MUSIC_PROVIDER": ""},
            clear=False,
        ):
            config = load_config()
        self.assertEqual(config["music"]["provider"], "bundled")
        theme = (
            Path(__file__).resolve().parents[1]
            / "assets/audio/ledger-theme-96s.mp3"
        )
        self.assertTrue(theme.exists())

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
                dry_run=False,
                no_music=False,
                music_file=None,
            )
            process_record(record, config, args)

            out_dir = Path(temp) / "test-company"
            for filename in ("voice.wav", "music.mp3", "mix.wav", "mix.mp3", "metadata.json"):
                self.assertTrue((out_dir / filename).exists(), filename)
            self.assertGreater(ffprobe_duration(out_dir / "mix.wav"), 2.0)
            metadata = json.loads((out_dir / "metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(metadata["music"]["provider"], "bundled")
            self.assertEqual(metadata["tts"]["provider"], "local")
            self.assertTrue(metadata["files"]["mix_mp3"])


if __name__ == "__main__":
    unittest.main()
