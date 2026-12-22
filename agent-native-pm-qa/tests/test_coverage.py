"""Synthetic copy checks. No credentials, service, or persistent user data."""

import json
import subprocess
import sys
import unittest

from scripts import check_conclusion as cc


class CoverageTest(unittest.TestCase):
    def setUp(self):
        self.packet = {
            "text": "1. 预览页点确认，日历不会更新。\n2. 保存页点确认，日历会更新。",
            "questions": {"Q1": ["C1"], "Q2a": ["C2"]},
            "checks": [
                {
                    "q": "Q1",
                    "claim": "C1",
                    "point": 1,
                    "condition": "预览页",
                    "action": "点确认",
                    "result": "日历不会更新",
                    "rule": "calendar.change",
                    "effect": "no",
                },
                {
                    "q": "Q2a",
                    "claim": "C2",
                    "point": 2,
                    "condition": "保存页",
                    "action": "点确认",
                    "result": "日历会更新",
                    "rule": "calendar.change",
                    "effect": "yes",
                },
            ],
        }

    def test_vague_and_contradictory_copy(self):
        for text in [
            "1. 满足要求后系统会按对应规则处理。",
            "1. 点击确认后，日历会更新。\n2. 点击确认后，日历不会更新。",
            "1. 日历会更新；日历不会更新。",
        ]:
            with self.assertRaises(ValueError):
                cc.review(text)
        for line in ["1. 重新点击一次就可以了。", "1. 本次测试账号的日志已经证实了这个结果。"]:
            self.assertTrue(cc.review(line)[1])
        self.assertFalse(cc.review("1. 保存后，系统会修改日历。")[1])
        self.assertEqual(cc.coverage(self.packet)[0], 2)

    def test_do_not_detach_condition_from_result(self):
        self.packet["text"] = self.packet["text"].replace("，", "。")
        self.assertEqual(cc.coverage(self.packet)[0], 2)
        self.assertEqual(cc.review("1. 能联网时，保留预览。\n2. 不能联网时，保留预览。")[0], 2)
        with self.assertRaisesRegex(ValueError, "相反"):
            cc.review("1. 预览页点确认。日历会更新。\n2. 预览页点确认。日历不会更新。")

    def test_missing_claim_point_or_context(self):
        for change in [
            {"questions": {"Q1": ["C1", "C3"], "Q2a": ["C2"]}},
            {"checks": self.packet["checks"][:1]},
            {"text": self.packet["text"] + "\n3. 没有证据的判断。"},
            {"text": self.packet["text"].replace("保存页", "")},
        ]:
            with self.assertRaises(ValueError):
                cc.coverage({**self.packet, **change})

    def test_opposite_meanings_across_different_wording(self):
        self.packet["text"] = "1. 预览页点确认，日历不会更新。\n2. 预览页点确认，日历会变成新安排。"
        self.packet["checks"][1].update(condition="预览页", result="变成新安排")
        with self.assertRaisesRegex(ValueError, "方向"):
            cc.coverage(self.packet)

    def test_negation_cannot_be_dropped_from_mapping(self):
        self.packet["checks"][0].update(result="会更新", effect="yes")
        with self.assertRaises(ValueError):
            cc.coverage(self.packet)
        self.packet["checks"][0]["result"] = "日历不会更新"
        with self.assertRaises(ValueError):
            cc.coverage(self.packet)

    def test_cli_and_duplicate_question_never_echo_input(self):
        raw = json.dumps(self.packet, ensure_ascii=False)
        for data, expected in [(raw, 0), (raw.replace('"questions":', '"questions":{},"questions":'), 1)]:
            r = subprocess.run(
                [sys.executable, "-B", cc.__file__, "--coverage"],
                text=True,
                capture_output=True,
                input=data,
                check=False,
            )
            self.assertEqual(r.returncode, expected, r.stderr)
            self.assertNotIn("日历", r.stdout + r.stderr)
