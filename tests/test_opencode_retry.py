#!/usr/bin/env python3
"""Tests for the opencode JSON validation and corrective retry."""
import json
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# The pipeline module imports the Google Sheets client at module load. Stub it
# so the retry logic can be tested without credentials or network access.
for name in ("gspread", "oauth2client", "oauth2client.service_account"):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules["oauth2client.service_account"].ServiceAccountCredentials = object

from scripts.opencode_pipeline import run_opencode_json


def _response(key, ids):
    return json.dumps({key: [{"id": item_id} for item_id in ids]})


class OpencodeRetryTests(unittest.TestCase):
    def test_valid_response_does_not_retry(self):
        with mock.patch(
            "scripts.opencode_pipeline.run_opencode",
            return_value=(_response("results", ["1", "2"]), 0),
        ) as run:
            results = run_opencode_json(
                "prompt", "results", ["1", "2"], 10, "test", ""
            )
        self.assertEqual([r["id"] for r in results], ["1", "2"])
        self.assertEqual(run.call_count, 1)

    def test_invalid_json_retries_once(self):
        with mock.patch(
            "scripts.opencode_pipeline.run_opencode",
            side_effect=[
                ("not json", 0),
                (_response("results", ["1", "2"]), 0),
            ],
        ) as run:
            results = run_opencode_json(
                "prompt", "results", ["1", "2"], 10, "test", ""
            )
        self.assertEqual([r["id"] for r in results], ["1", "2"])
        self.assertEqual(run.call_count, 2)
        self.assertIn("CORRECTIVE RETRY", run.call_args_list[1].args[0])

    def test_missing_id_retries_then_returns_partial(self):
        with mock.patch(
            "scripts.opencode_pipeline.run_opencode",
            side_effect=[
                (_response("scripts", ["1"]), 0),
                (_response("scripts", ["1"]), 0),
            ],
        ) as run:
            results = run_opencode_json(
                "prompt", "scripts", ["1", "2"], 10, "test", ""
            )
        self.assertEqual([r["id"] for r in results], ["1"])
        self.assertEqual(run.call_count, 2)

    def test_two_invalid_responses_returns_empty(self):
        with mock.patch(
            "scripts.opencode_pipeline.run_opencode",
            side_effect=[("not json", 0), ("still not json", 1)],
        ) as run:
            results = run_opencode_json(
                "prompt", "scripts", ["1"], 10, "test", ""
            )
        self.assertEqual(results, [])
        self.assertEqual(run.call_count, 2)


if __name__ == "__main__":
    unittest.main()
