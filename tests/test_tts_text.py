#!/usr/bin/env python3
"""Tests for deterministic TTS text cleanup and chunking."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.tts_text import (
    chunk_text,
    estimate_duration_seconds,
    prepare_tts_text,
)


class TTSTextTests(unittest.TestCase):
    def test_currency_suffixes_are_spoken(self):
        self.assertEqual(
            prepare_tts_text("The startup raised $12M in a Series A."),
            "The startup raised 12 million dollars in a Series A.",
        )
        self.assertEqual(
            prepare_tts_text("It raised KSh 500M and US$1.5B."),
            "It raised 500 million Kenyan shillings and 1.5 billion US dollars.",
        )
        self.assertEqual(
            prepare_tts_text("The round was NGN 2.5B, with 25% follow-on."),
            "The round was 2.5 billion naira, with 25 percent follow-on.",
        )

    def test_currency_prefix_and_large_number(self):
        self.assertEqual(
            prepare_tts_text("A $3,800,000 seed round closed."),
            "A 3.8 million dollars seed round closed.",
        )
        self.assertEqual(
            prepare_tts_text("The valuation was $1.5 billion."),
            "The valuation was 1.5 billion dollars.",
        )
        self.assertEqual(
            prepare_tts_text("It raised usd 4M and R 50M."),
            "It raised 4 million US dollars and 50 million South African rand.",
        )

    def test_markdown_and_stage_directions_are_removed(self):
        text = "**Kenya** fintech raised $12M. (pause) [music] #AfricaTech"
        self.assertEqual(
            prepare_tts_text(text),
            "Kenya fintech raised 12 million dollars.",
        )

    def test_urls_emails_and_hashtags_are_not_spoken(self):
        text = (
            "Read more: https://example.com or email press@example.com. "
            "The round is 100% confirmed & closed. #Funding"
        )
        prepared = prepare_tts_text(text)
        self.assertNotIn("http", prepared)
        self.assertNotIn("example.com", prepared)
        self.assertNotIn("#", prepared)
        self.assertIn("100 percent confirmed and closed", prepared)

    def test_factual_values_are_preserved(self):
        text = (
            "M-KOPA raised $250 million in a Series D round led by "
            "Generation Investment Management in Kenya."
        )
        prepared = prepare_tts_text(text)
        self.assertIn("M-KOPA", prepared)
        self.assertIn("250 million dollars", prepared)
        self.assertIn("Generation Investment Management", prepared)
        self.assertIn("Kenya", prepared)

    def test_chunking_respects_sentence_boundaries(self):
        sentences = ["This is a factual sentence about a funding round."] * 100
        text = " ".join(sentences)
        chunks = chunk_text(text, max_chars=500)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(len(chunk), 500)
            self.assertTrue(chunk.endswith("."))

    def test_chunking_rejects_tiny_limits(self):
        with self.assertRaises(ValueError):
            chunk_text("Short text.", max_chars=100)

    def test_duration_estimate_is_positive(self):
        self.assertGreater(estimate_duration_seconds("One two three four five"), 0)
        self.assertEqual(estimate_duration_seconds(""), 0.0)

    def test_empty_text_is_safe(self):
        self.assertEqual(prepare_tts_text(""), "")
        self.assertEqual(chunk_text(""), [])


if __name__ == "__main__":
    unittest.main()
