"""Exercise the actual map and mocked Feishu transport; no remote or business writes."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from scripts import handbook as h
from scripts import handbook_config, handbook_local
from scripts.check_conclusion import review
from tests import test_business_map as fx


class EditorialTest(unittest.TestCase):
    def test_short_specific_is_not_rejected(self):
        self.assertEqual(review("1. 在编辑页点「确认」，只更新预览，不会改日历。"), (1, []))
        self.assertEqual(review("1. 1.5 小时的训练课可以提前预约。")[0], 1)

    def test_empty_reference_and_duplicate(self):
        for body in [
            "1. 不一定。",
            "1. 详见相关文档。",
            "1. 同上",
            "1. **已更新**",
            "1. 系统保留原计划。\n2. 系统保留原计划。",
        ]:
            with self.subTest(body=body), self.assertRaises(ValueError):
                review(body)

    def test_advice_does_not_truncate_or_echo(self):
        for line in [
            "确认后就生效。",
            "只要通过检查就一定会更新。",
            "Agent 27 已经命中快照。",
            "需要完整回答的条件。" * 40,
        ]:
            count, notes = review("1. " + line)
            self.assertEqual(count, 1)
            self.assertTrue(notes)
            self.assertNotIn(line, str(notes))


class HandbookTest(unittest.TestCase):
    def setUp(self):
        self.fx = fx.BusinessMapTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.fx.bind()
        observation = self.fx.observation()
        self.data = {
            "topic": "plan.day",
            "task": observation["task"],
            "entries": [self.fx.record(observation)["id"]],
            "heading": "日历中的日期何时改变？",
            "paragraphs": ["修改预览不改变日历。", "保存成功，日历才会变。"],
        }
        self.cfg = {
            "enabled": True,
            "provider": "feishu",
            "folder_name": "业务梳理",
            "type": "docx",
            "project": str(self.fx.root),
            "routes": {"plan.day": "课程编排"},
            "folder": "A" * 20,
            "documents": {"课程编排": "B" * 20},
        }
        self.config_path = self.fx.root / ".config/agent-native-pm-qa/handbook.json"
        self.config_path.parent.mkdir(parents=True, mode=0o700)
        self.save_config()
        self.rev = 2
        self.xml = '<title>课程编排</title><h1 id="intro">已有章节</h1><p id="intro1">已有内容。</p>'
        self.writes = []
        self.open = False
        self.bad = False
        cli = patch.object(h, "cli", side_effect=self.transport)
        self.mock = cli.start()
        self.addCleanup(cli.stop)

    def save_config(self):
        self.config_path.write_text(json.dumps(self.cfg), encoding="utf-8")
        self.config_path.chmod(0o600)

    def run_cli(self, *args, body=None, fail=False):
        proc = subprocess.run(
            [sys.executable, "-B", h.__file__, *args],
            input=json.dumps(body) if body else "",
            cwd=self.fx.root,
            env={**os.environ, "HOME": str(self.fx.root)},
            check=False,
            capture_output=True,
            text=True,
        )
        if fail:
            self.assertNotEqual(proc.returncode, 0)
            self.assertNotIn("Traceback", proc.stderr)
            return proc.stderr
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def transport(self, *args, body=None):
        if args[:3] == ("drive", "files", "list"):
            self.assertEqual(args[args.index("--folder-token") + 1], "A" * 20)
            return {"files": [{"token": "B" * 20, "type": "docx", "name": "课程编排"}], "has_more": False}
        if args[1] == "+permission-get-setting":
            return {
                "permission_public": {
                    "external_access_entity": "open" if self.open else "closed",
                    "link_share_entity": "anyone_readable" if self.open else "closed",
                }
            }
        if args[1] == "+fetch":
            return {"document": {"content": self.xml, "revision_id": self.rev, "document_id": "B" * 20}}
        self.assertEqual(args[:2], ("docs", "+update"))
        self.assertEqual(args[args.index("--revision-id") + 1], str(self.rev))
        op = args[args.index("--command") + 1]
        self.writes.append(op)
        self.rev += 1
        if self.bad:
            return {}
        incoming = ET.fromstring("<root>" + body + "</root>")
        for n, node in enumerate(incoming):
            node.set("id", f"s{self.rev}_{n}")
        extra = "".join(ET.tostring(node, encoding="unicode") for node in incoming)
        if op == "append":
            self.xml += extra
        else:
            self.assertEqual(op, "block_replace")
            self.assertEqual(args[args.index("--start-block-id") + 1], "s3_0")
            self.assertEqual(args[args.index("--end-block-id") + 1], "s3_2")
            self.xml = self.xml.split('<h1 id="s3_0">')[0] + extra
        return {}

    def process(self, apply=True, external=False, revision=None):
        if apply and revision is None:
            revision = self.process(False).get("revision")
        return h.deliver(
            self.fx.root,
            self.fx.folder,
            self.data,
            self.cfg,
            fx.RUNTIME,
            apply,
            external,
            revision,
        )

    def test_preview_append_read_back_and_deduplicate(self):
        self.assertEqual(self.fx.locate()["handbook"]["pending"], 0)
        self.assertFalse(self.process(False)["confirmed"])
        self.assertFalse(self.writes)
        self.assertTrue(self.process()["confirmed"])
        self.assertEqual(self.fx.locate()["handbook"]["pending"], 0)
        self.assertEqual(self.process()["operation"], "unchanged")
        self.assertEqual(self.writes, ["append"])
        self.data["paragraphs"][0] = "只改预览，不会改变日历。"
        self.assertTrue(self.process()["confirmed"])
        self.assertEqual(self.writes, ["append", "block_replace"])
        self.assertIn("已有内容。", self.xml)
        self.assertNotIn(
            self.data["paragraphs"][0], (self.fx.folder / "handbook-receipts.json").read_text()
        )

    def test_public_link_requires_approval_and_revision(self):
        self.open = True
        self.assertTrue(self.process(False)["external_or_unknown"])
        with self.assertRaises(ValueError):
            self.process()
        with self.assertRaises(ValueError):
            self.process(external=True, revision=1)
        self.assertFalse(self.writes)
        self.assertTrue(self.process(external=True)["confirmed"])

    def test_no_receipt_on_uncertain_result(self):
        self.bad = True
        with self.assertRaises(ValueError):
            self.process()
        self.assertEqual(self.writes, ["append"])
        self.assertEqual(self.fx.locate()["handbook"]["pending"], 1)

    def test_new_candidate_supersedes_old_and_no_network(self):
        self.fx.record(self.fx.observation(evidence={}))
        with self.assertRaises(ValueError):
            self.process()
        self.mock.assert_not_called()
        self.assertEqual(self.fx.locate()["handbook"]["needs_evidence"], 0)
        self.assertIn("not_verified", self.fx.locate()["history"][0]["publish_blockers"])

    def test_changed_code_and_wrong_project(self):
        self.cfg["project"] = "other"
        with self.assertRaises(ValueError):
            self.process()
        self.cfg["project"] = str(self.fx.root)
        self.fx.put(fx.ENTRY, "class CourseController { }")
        with self.assertRaises(ValueError):
            self.process()
        self.mock.assert_not_called()

    def test_edited_section_or_changed_heading_never_overwritten(self):
        self.process()
        self.xml = self.xml.replace("修改预览不改变日历。", "同事补充。")
        with self.assertRaises(ValueError):
            self.process()
        self.data["heading"] = "日历何时改变？"
        with self.assertRaises(ValueError):
            self.process()
        self.assertEqual(self.writes, ["append"])

    def test_refuse_raw_data(self):
        for line in [
            "用户密钥",
            "abc@example.com",
            "|图|表|",
            "<p>markup</p>",
            "http://example.invalid",
            "MuMu 观察到的情况",
            "读取 .agent-knowledge",
        ]:
            self.data["paragraphs"] = [line]
            with self.assertRaises(ValueError):
                self.process()
        self.mock.assert_not_called()

    def test_reused_human_section_is_not_owned(self):
        self.xml += '<h1 id="h">日历中的日期何时改变？</h1><p id="one">修改预览不改变日历。</p><p id="two">保存成功，日历才会变。</p>'
        self.assertEqual(self.process()["operation"], "unchanged")
        self.data["paragraphs"][0] = "同题新解释。"
        with self.assertRaises(ValueError):
            self.process()
        self.assertFalse(self.writes)

    def test_conflict_and_foreign_runtime_block(self):
        with self.assertRaises(ValueError):
            h.deliver(self.fx.root, self.fx.folder, self.data, self.cfg, "a" * 64)
        self.data["entries"] = [
            self.fx.record(self.fx.observation(conflict=True, task=self.data["task"]))["id"]
        ]
        with self.assertRaises(ValueError):
            self.process()
        self.mock.assert_not_called()

    def test_missing_disabled_legacy_and_unmatched_are_inert(self):
        self.config_path.unlink()
        self.assertEqual(self.run_cli("--apply")["state"], "disabled")
        legacy = {k: v for k, v in self.cfg.items() if k not in ("enabled", "provider", "type")}
        active = self.cfg.copy()
        for self.cfg, state in [
            (legacy, "disabled"),
            (dict(active, enabled=False), "disabled"),
            (dict(active, routes={"food": "课程编排"}), "unmatched"),
        ]:
            self.save_config()
            self.assertEqual(
                self.fx.locate()["handbook"], {"state": state, "pending": 0, "needs_evidence": 0}
            )
            self.assertEqual(self.run_cli("--status", "--topic", "plan.day")["state"], state)
            self.assertEqual(self.run_cli("--apply", body={"topic": "plan.day"})["operation"], "skipped")
            self.assertFalse(self.process()["confirmed"])
        self.mock.assert_not_called()
        self.assertFalse((self.fx.folder / "handbook-receipts.json").exists())

    def test_config_private_duplicate_and_isolated(self):
        self.assertEqual(self.run_cli("--status")["documents"], 1)
        self.assertNotIn("B" * 20, str(self.run_cli("--status", "--topic", "plan.day")))
        self.cfg["project"] = str(self.fx.root.parent)
        self.save_config()
        self.assertEqual(self.fx.locate()["handbook"]["state"], "other_project")
        self.config_path.write_text('{"enabled":false,"enabled":true}')
        self.assertIn("重复", self.run_cli("--status", fail=True))
        self.assertEqual(self.fx.locate()["handbook"]["state"], "check_config_or_receipts")
        self.config_path.chmod(0o644)
        self.assertIn("600", self.run_cli("--status", fail=True))
        self.mock.assert_not_called()

    def test_no_folder_match_or_wrong_type(self):
        self.mock.side_effect = None
        entry = {"token": "B" * 20, "type": "docx", "name": "课程编排"}
        for files in ([], [entry, entry], [dict(entry, type="sheet")], [dict(entry, parent_token="moved")]):
            self.mock.return_value = {"has_more": False, "files": files}
            with self.assertRaises(ValueError):
                self.process()
        self.assertTrue(all(call.args[1] == "files" for call in self.mock.call_args_list))
        self.mock.side_effect = [
            {"has_more": True, "files": [], "next_page_token": "more"},
            {"has_more": False, "files": [entry]},
        ]
        h.membership(handbook_config.resolve(self.fx.root, self.cfg, "plan.day")[1])
        self.assertIn("more", self.mock.call_args.args)

    def local(self, kind="md", name="课程", original="前言。"):
        directory = self.fx.root / "资料"
        directory.mkdir(exist_ok=True)
        path = directory / (name + "." + kind)
        path.write_bytes(original.encode())
        path.chmod(0o640)
        self.cfg.update(
            provider="local",
            folder=str(directory),
            type="md",
            documents={"课程编排": {"target": path.name, "type": kind}, "其他": "不用读.md"},
        )
        self.save_config()
        return path

    def test_local_cli_markdown_preview_apply_and_unchanged(self):
        path = self.local(original="\ufeff# 保留\r\n\r\n原有正文。")
        old = path.read_bytes()
        status = self.run_cli("--status", "--topic", "plan.day")
        self.assertEqual(
            status, {"state": "matched", "document": "课程编排", "provider": "local", "type": "md"}
        )
        args = ["--runtime", fx.RUNTIME]
        preview = self.run_cli(*args, body=self.data)
        self.assertEqual(path.read_bytes(), old)
        self.assertFalse(preview["confirmed"])
        result = self.run_cli(*args, "--apply", "--confirmed-revision", preview["revision"], body=self.data)
        self.assertTrue(result["confirmed"])
        self.assertEqual(path.stat().st_mode & 0o777, 0o640)
        self.assertTrue(path.read_bytes().startswith(old + b"\r\n\r\n## "))
        self.assertEqual(self.fx.locate()["handbook"]["pending"], 0)
        before = path.stat().st_ino
        self.assertEqual(self.process(revision=result["revision"])["operation"], "unchanged")
        self.assertEqual(path.stat().st_ino, before)
        self.assertFalse((path.parent / "不用读.md").exists())
        self.mock.assert_not_called()

    def test_local_txt_and_destination_receipts(self):
        self.process()
        path = self.local("txt")
        self.assertEqual(self.fx.locate()["handbook"]["pending"], 0)
        self.assertTrue(self.process(revision=self.process(False)["revision"])["confirmed"])
        self.assertEqual(self.fx.locate()["handbook"]["pending"], 0)
        self.assertIn("【日历中的日期何时改变？】", path.read_text())
        path.write_text(path.read_text() + "【别的内容】\n\n保留。")
        self.data["paragraphs"][0] = "改预览不会影响日历。"
        self.assertEqual(self.process(revision=self.process(False)["revision"])["operation"], "replace")
        self.assertTrue(path.read_text().endswith("【别的内容】\n\n保留。"))
        self.assertNotIn("修改预览不改变日历。", path.read_text())
        self.local("md", name="新目录归属")
        self.assertEqual(self.fx.locate()["handbook"]["pending"], 0)
        self.assertEqual(self.process(False)["operation"], "append")
        self.assertEqual(self.writes, ["append"])

    def test_local_user_edits_rename_and_duplicates(self):
        path = self.local()
        self.process(revision=self.process(False)["revision"])
        original = path.read_text()
        for changed in (
            original.replace("修改预览", "同事改了"),
            original.replace("日期", "时间"),
            original + original,
        ):
            path.write_text(changed)
            with self.assertRaises(ValueError):
                self.process(False)
            self.assertEqual(path.read_text(), changed)
        self.mock.assert_not_called()

    def test_local_stale_preview_and_changed_draft(self):
        path = self.local()
        preview = self.process(False)
        self.data["paragraphs"][0] = "新稿。"
        with self.assertRaises(ValueError):
            self.process(revision=preview["revision"])
        preview = self.process(False)
        path.write_text("刚刚补写的前言。")
        with self.assertRaises(ValueError):
            self.process(revision=preview["revision"])
        self.assertEqual(path.read_text(), "刚刚补写的前言。")
        self.assertEqual(self.fx.locate()["handbook"]["pending"], 0)
        self.mock.assert_not_called()

    def test_local_invalid_targets(self):
        path = self.local()
        original = self.cfg["documents"]["课程编排"]
        for value in (str(path), "../课程.md", "别处/课程.md", "不支持.docx", "其他.txt", ".隐藏.md"):
            self.cfg["documents"]["课程编排"] = value
            with self.assertRaises(ValueError):
                self.process(False)
        self.cfg["documents"]["课程编排"] = original
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            self.process(False)
        self.assertFalse(path.exists())
        path.symlink_to(self.fx.root / "pom.xml")
        with self.assertRaises(ValueError):
            self.process(False)
        self.mock.assert_not_called()

    def test_local_block_before_read_if_incomplete_evidence(self):
        self.local()
        self.fx.record(self.fx.observation(evidence={}))
        with patch.object(handbook_local, "read_file") as read_file:
            with self.assertRaises(ValueError):
                self.process(False)
            read_file.assert_not_called()
        self.mock.assert_not_called()

    def test_six_document_examples_route_by_business_not_word_count(self):
        db = fx.Map(self.fx.root, self.fx.folder)
        for provider in ("feishu", "local"):
            sample = (
                Path(h.__file__).resolve().parents[1] / "references" / f"handbook.{provider}.example.json"
            )
            cfg = json.loads(sample.read_text())
            self.assertIs(cfg["enabled"], False)
            cfg.update(enabled=True, project=str(self.fx.root))
            if provider == "feishu":
                cfg["folder"] = "A" * 20
                cfg["documents"] = {name: f"exampletoken{n}" for n, name in enumerate(cfg["documents"])}
            for title in ("创建计划", "记录饮食", "记录运动", "安全风险", "知识问答", "创建课程"):
                topic = fx.rank(db.topics, title)[0]
                self.assertEqual(handbook_config.resolve(self.fx.root, cfg, topic)[1].name, title)
            for other in ("profile", "intent", "sleep"):
                self.assertIsNone(handbook_config.resolve(self.fx.root, cfg, other)[1])
        self.mock.assert_not_called()

    def test_cloud_preview_bound_to_draft_and_permissions(self):
        preview = self.process(False)
        self.assertEqual(preview["document_revision"], 2)
        self.open = True
        with self.assertRaises(ValueError):
            self.process(external=True, revision=preview["revision"])
        self.open = False
        self.data["paragraphs"][1] = "这是另一份稿件。"
        with self.assertRaises(ValueError):
            self.process(revision=preview["revision"])
        self.assertFalse(self.writes)

    def test_local_same_bytes_in_another_destination_require_fresh_preview(self):
        first = self.local()
        preview = self.process(False)
        second = self.local(name="其他目录的同名业务")
        with self.assertRaises(ValueError):
            self.process(revision=preview["revision"])
        self.assertEqual(first.read_bytes(), second.read_bytes())
        self.assertFalse((self.fx.folder / "handbook-receipts.json").exists())
        self.mock.assert_not_called()

    def test_local_human_content_cannot_be_claimed(self):
        path = self.local(
            original="## 日历中的日期何时改变？\n\n修改预览不改变日历。\n\n保存成功，日历才会变。\n"
        )
        original = path.read_bytes()
        self.assertEqual(self.process()["operation"], "unchanged")
        self.data["paragraphs"][0] = "有变化。"
        with self.assertRaises(ValueError):
            self.process()
        self.assertEqual(original, path.read_bytes())
        self.mock.assert_not_called()

    def test_same_task_allows_multiple_runs_not_cross_task(self):
        other = self.fx.record(self.fx.observation(case="day.cancel"))
        original = list(self.data["entries"])
        self.data["entries"].append(other["id"])
        with self.assertRaisesRegex(ValueError, "different_or_legacy_task"):
            self.process(False)
        self.mock.assert_not_called()
        second = self.fx.observation(task=self.data["task"], case="day.cancel", questions=["Q2", "Q3a"])
        self.data["entries"] = original + [self.fx.record(second)["id"]]
        self.assertTrue(self.process()["confirmed"])
        self.assertEqual(self.writes, ["append"])

    def test_recheck_approval_binds_evidence_and_snapshot(self):
        self.local()
        preview = self.process(False)
        other = self.fx.observation()
        self.data.update(task=other["task"], entries=[self.fx.record(other)["id"]])
        with self.assertRaisesRegex(ValueError, "预览"):
            self.process(revision=preview["revision"])
        self.fx.put(fx.MAIN + "Unrelated.java", "class Unrelated {}")
        row = self.fx.locate(self.data["task"])["history"][0]
        self.assertIn("snapshot_changed", row["reasons"])
        self.assertFalse(row["publishable"])
        with self.assertRaisesRegex(ValueError, "snapshot_changed"):
            self.process(False)
        self.mock.assert_not_called()

    def test_off_period_preview_and_failure_are_distinct(self):
        self.cfg["enabled"] = False
        self.save_config()
        self.fx.record(self.fx.observation(case="day.other"))
        self.cfg["enabled"] = True
        self.save_config()
        self.process(False)
        self.assertEqual(self.fx.locate()["handbook"]["pending"], 0)
        self.assertFalse((self.fx.folder / "handbook-pending.json").exists())
        self.bad = True
        with self.assertRaises(ValueError):
            self.process()
        self.assertEqual(self.fx.locate()["handbook"]["pending"], 1)
        self.cfg["enabled"] = False
        self.save_config()
        self.assertEqual(self.fx.locate()["handbook"]["pending"], 0)
        self.cfg["enabled"] = True
        self.save_config()
        self.fx.record(self.fx.observation(evidence={}))
        hb = self.fx.locate()["handbook"]
        self.assertEqual((hb["pending"], hb["needs_evidence"]), (0, 1))
        self.local()
        self.assertEqual(self.fx.locate()["handbook"]["needs_evidence"], 0)

    def fail_receipt(self):
        with (
            patch.object(h, "save", side_effect=OSError("simulated receipt failure")),
            self.assertRaises(OSError),
        ):
            self.process()
        journal = (self.fx.folder / "handbook-pending.json").read_text()
        self.assertNotIn(self.data["heading"], journal)
        self.assertNotIn(self.data["paragraphs"][0], journal)
        self.assertIn("verified", journal)
        self.assertEqual(self.fx.locate()["handbook"]["pending"], 1)

    def test_local_receipt_failure_recover_without_overwriting(self):
        path = self.local()
        self.fail_receipt()
        before = path.stat().st_ino
        recovered = self.process()
        self.assertTrue(recovered["recovered"])
        self.assertEqual(recovered["operation"], "unchanged")
        self.assertEqual(path.stat().st_ino, before)
        self.assertEqual(self.fx.locate()["handbook"]["pending"], 0)
        self.data["paragraphs"][0] = "预览不影响日历。"
        self.assertEqual(self.process()["operation"], "replace")
        self.assertEqual(path.read_text().count(self.data["heading"]), 1)
        self.mock.assert_not_called()

    def test_local_edit_during_journal_write_is_not_overwritten(self):
        path = self.local()
        prepare = h.Journal.prepare

        def edit(journal, revision):
            prepare(journal, revision)
            path.write_text("人工追加的说明。")

        with patch.object(h.Journal, "prepare", edit), self.assertRaisesRegex(ValueError, "其他人修改"):
            self.process()
        self.assertEqual(path.read_text(), "人工追加的说明。")
        self.assertFalse((self.fx.folder / "handbook-receipts.json").exists())

    def test_replaced_during_readback_is_not_claimed(self):
        self.local()
        read_file = handbook_local.read_file

        def swap_if_written(file):
            if self.data["heading"] in file.read_text():
                copy = file.with_suffix(".copy")
                copy.write_bytes(file.read_bytes())
                os.replace(copy, file)
            return read_file(file)

        with (
            patch.object(handbook_local, "read_file", swap_if_written),
            self.assertRaisesRegex(ValueError, "回读"),
        ):
            self.process()
        self.assertFalse((self.fx.folder / "handbook-receipts.json").exists())
        self.assertTrue(self.process()["ownership_unconfirmed"])

    def test_rebuilt_identical_local_file_is_not_owned(self):
        path = self.local()
        self.fail_receipt()
        new = path.with_suffix(".tmp")
        new.write_bytes(path.read_bytes())
        os.replace(new, path)
        with self.assertRaisesRegex(ValueError, "补回执"):
            self.process()
        self.assertFalse((self.fx.folder / "handbook-receipts.json").exists())
        self.mock.assert_not_called()

    def test_cloud_receipt_failure_recover_and_edit(self):
        self.fail_receipt()
        self.assertTrue(self.process()["recovered"])
        self.assertEqual(self.writes, ["append"])
        self.data["paragraphs"][0] = "改预览不更新日历。"
        self.assertTrue(self.process()["confirmed"])
        self.assertEqual(self.writes, ["append", "block_replace"])

    def test_intent_without_readback_never_claims_human_content(self):
        self.bad = True
        with self.assertRaises(ValueError):
            self.process()
        self.xml += '<h1 id="h">日历中的日期何时改变？</h1><p id="1">修改预览不改变日历。</p><p id="2">保存成功，日历才会变。</p>'
        self.assertTrue(self.process()["ownership_unconfirmed"])
        self.data["paragraphs"][0] = "另一份说明。"
        with self.assertRaises(ValueError):
            self.process(False)
        self.assertEqual(self.writes, ["append"])
