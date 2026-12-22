"""Offline checks for the review protocol. No external model calls."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import review


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.packet = {"question": "Delivered?", "evidence": {"E1": "Failed"},
                       "claims": {"C1": "Always delivered"}}
        self.first = {"answer": "No", "refs": ["E1"], "limits": "One sample"}
        self.checks = {"C1": {"verdict": "实质冲突", "refs": ["E1"], "reason": "Failed"}}
        self.calls = []

    def invoke(self, prompt, data):
        self.calls.append((prompt, data))
        return self.first if len(self.calls) == 1 else self.checks

    def test_blind_first_round_and_conflict(self):
        result = review.review(self.packet, self.invoke)
        self.assertEqual(result["status"], "需人工纠错")
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(set(self.calls[0][1]), {"question", "evidence"})
        self.assertEqual(self.calls[1][1], {**self.packet, "independent": self.first})

    def test_question_to_claim_map_is_second_round_only(self):
        self.packet["questions"] = {"Q1": ["C1"], "Q2a": ["C1"]}
        review.review(self.packet, self.invoke)
        self.assertNotIn("questions", self.calls[0][1])
        self.assertEqual(self.calls[1][1]["questions"], self.packet["questions"])
        self.calls.clear()
        self.packet["questions"]["Q2a"] = ["C2"]
        with self.assertRaises(ValueError):
            review.review(self.packet, self.invoke)
        self.assertFalse(self.calls)

    def test_incomplete_evidence(self):
        self.checks["C1"]["verdict"] = "证据不足"
        self.assertEqual(review.review(self.packet, self.invoke)["status"], "待复核")

    def test_invalid_citation_stops_second_round(self):
        self.first["refs"] = ["E2"]
        with self.assertRaises(ValueError):
            review.review(self.packet, self.invoke)
        self.assertEqual(len(self.calls), 1)

    def test_missing_claim(self):
        self.packet["claims"]["C2"] = "Another claim"
        with self.assertRaises(ValueError):
            review.review(self.packet, self.invoke)

    def test_duplicate_ids(self):
        with self.assertRaises(ValueError):
            json.loads('{"E1":1,"E1":2}', object_pairs_hook=review.unique)

    def test_gateway_and_tool_restrictions(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"CODEX_HOME": root}):
            for url, host, allowed in [
                ("https://gateway.test/v1", "gateway.test", True),
                ("https://gateway.test/v1", "other.test", False),
                ("https://gateway.test:8443", "gateway.test", False),
                ("http://gateway.test", "gateway.test", False),
                ("https://someone@gateway.test", "gateway.test", False),
                ("https://gateway.test/?id=x", "gateway.test", False),
                ("https://gateway.example.invalid", "gateway.example.invalid", False),
            ]:
                with self.subTest(url=url, host=host):
                    Path(root, "config.toml").write_text(
                        'model_provider="custom"\n[model_providers.custom]\n'
                        f'base_url="{url}"\n[mcp_servers.demo]\n', encoding="utf-8")
                    if allowed:
                        args = review.command(host)
                        self.assertIn("mcp_servers.demo.enabled=false", args)
                        self.assertIn("read-only", args)
                    else:
                        with self.assertRaises(ValueError):
                            review.command(host)


if __name__ == "__main__":
    unittest.main()
