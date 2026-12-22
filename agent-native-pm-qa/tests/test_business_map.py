"""Offline, generated Git fixture only. No developer project, App or live data."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.business_map import Map, rank
from scripts.pmqa_graph import Graph, read

CLI = Path(__file__).resolve().parents[1] / "scripts/business_map.py"
MAIN = "agent-native-server/src/main/java/example/"
ENTRY = MAIN + "CourseController.java"
NEIGHBOR = MAIN + "PreviewService.java"
CONFIG = "agent-native-server/src/main/resources/application.yml"
QUESTION = "后续训练日的具体课程，什么时候生成、什么时候会调整？"
RUNTIME = hashlib.sha256(b"test|app-v1|server-v1|route-A").hexdigest()
DECISION = {"action": "打开日历", "result": "展示卡片", "effect": "yes", "exception": "休息日"}
BOTH = {"debug": "D1", "app": "A2", "review": "R1"}


class BusinessMapTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.folder = self.root / ".agent-knowledge"
        self.git("init", "-q")
        self.put("pom.xml", "<project/>")
        self.put(ENTRY, "class CourseController {\n public void openDay() {}\n}")
        self.put(NEIGHBOR, "class PreviewService {\n public int create() {return 1;}\n}")
        self.put(CONFIG, "test: on")
        self.put(".env.test", "not-for-map")
        self.put(".biz-docs/04-样例.md", "资料只作导航")
        self.git("add", ".")
        self.git(
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "fixture",
        )

    def put(self, name, text):
        f = self.root / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")

    def git(self, *cmd):
        return subprocess.check_output(["git", *cmd], cwd=self.root, text=True)

    def cli(self, *args, body=QUESTION, fail=False):
        text = body if isinstance(body, str) else json.dumps(body)
        r = subprocess.run(
            [sys.executable, "-B", str(CLI), *args],
            cwd=self.root,
            text=True,
            input=text,
            capture_output=True,
            check=False,
            env={**os.environ, "HOME": str(self.root), "PMQA_CODEGRAPH": str(self.root / "missing-cli")},
        )
        if fail:
            self.assertNotEqual(r.returncode, 0)
            self.assertNotIn("Traceback", r.stderr)
            return r.stderr
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def bind(self):
        self.cli(
            "discover",
            body={"topic": "plan.day", "aliases": ["下一节安排"], "symbols": ["CourseController#openDay"]},
        )
        self.cli(
            "discover",
            body={"topic": "plan.create", "aliases": ["入门课"], "symbols": ["PreviewService#create"]},
        )

    def locate(self, task=None):
        extra = ["--task", task] if task else []
        return self.cli("locate", "--no-graph", "--runtime", RUNTIME, *extra)

    def observation(self, **change):
        result = self.locate(change.get("task"))
        data = {
            "topic": "plan.day",
            "task": result["task"],
            "questions": ["Q1"],
            "snapshot": result["snapshot"],
            "run": result["run"],
            "case": "day.open",
            "condition": "条件一",
            "finding": "出现卡片",
            "test": "首次打开再重进",
            "counterexample": "休息日不展示",
            "dependencies": [ENTRY],
            "evidence": BOTH,
        }
        if "review" in change.get("evidence", BOTH):
            data.update(review={"claims": ["C1"], "verdict": "支持"}, decision=DECISION)
        return {**data, **change}

    def record(self, data, fail=False):
        return self.cli("record", "--runtime", RUNTIME, body=data, fail=fail)

    def test_routing_and_multiple_facets(self):
        db = Map(self.root, self.folder)
        for q, key in [
            (QUESTION, "plan.day"),
            ("计划续期后会直接保存并生成具体课程吗？", "plan.renew"),
            ("睡眠分析的流式结果是怎么返回的？", "sleep"),
            ("训练后什么时候会触发后续计划调整？", "plan.adaptive"),
            ("不同版本的用户创建计划为什么走不同的流程？", "plan.route"),
            ("问卷全空提交", "goal.intake"),
            ("阶段预览", "goal.preview"),
            ("长期记忆", "memory"),
        ]:
            self.assertEqual(rank(db.topics, q)[0], key)
        self.assertEqual(rank(db.topics, QUESTION), ["plan.day", "course.adjust"])
        self.assertEqual(rank(db.topics, "未知板块"), [])
        for row in db.topics.values():
            self.assertLessEqual(set(row["related"]), db.topics.keys())

    def test_cold_warm_caches_no_raw_input_or_env(self):
        result = self.locate()
        self.assertEqual(result["phase"], "cold")
        tile = self.folder / result["module"]
        self.assertIn("CourseController", read(tile)["class_candidates"])
        self.assertIn(".biz-docs/04-样例.md", read(tile)["hints"])
        mtime = tile.stat().st_mtime_ns
        self.assertEqual(self.locate()["phase"], "warm")
        self.assertEqual(mtime, tile.stat().st_mtime_ns)
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertNotIn(".env.test", read(self.folder / "manifest.json")["files"])
        self.assertNotIn(QUESTION, "".join(p.read_text() for p in self.folder.rglob("*.json")))

    def test_read_only_never_creates_or_mutates(self):
        self.cli("locate", "--read-only")
        self.cli("record", "--read-only", fail=True)
        self.assertFalse(self.folder.exists())
        self.bind()
        self.locate()

        def ages():
            return {p: p.stat().st_mtime_ns for p in self.folder.rglob("*")}

        old = ages()
        self.put(ENTRY, "class CourseController {}")
        r = self.cli("locate", "--read-only")
        self.assertIn("CourseController#openDay", r["missing"])
        self.assertEqual(ages(), old)
        self.assertFalse((self.root / ".cache").exists())

    def test_new_module_needs_source_and_is_learned(self):
        data = {
            "topic": "new.zone",
            "label": "新板块",
            "aliases": ["滚动新区"],
            "symbols": ["Missing#x"],
            "related": ["plan.day"],
        }
        self.cli("discover", body=data, fail=True)
        self.assertIsNone(self.cli("locate", "--no-graph", body="滚动新区")["primary"])
        data["symbols"] = ["PreviewService#create"]
        self.cli("discover", body=data)
        result = self.cli("locate", "--no-graph", body="滚动新区")
        self.assertEqual(result["primary"], "new.zone")
        self.assertEqual(result["anchors"], data["symbols"])
        self.assertIn("plan.day", result["related"])
        self.cli("discover", body={**data, "topic": "../unsafe"}, fail=True)

    def test_rename_replaces_only_missing_anchor(self):
        self.bind()
        data = {
            "topic": "plan.day",
            "aliases": ["新入口"],
            "symbols": ["PreviewService#create"],
            "retire": ["CourseController#openDay"],
        }
        self.cli("discover", body=data, fail=True)
        self.put(ENTRY, "class CourseController {}")
        self.cli("discover", body=data)
        result = self.locate()
        self.assertEqual(result["anchors"], data["symbols"])
        self.assertFalse(result["missing"])

    def test_levels_and_repeat_gate(self):
        self.bind()
        for ev, expected in [
            ({}, "static_candidate"),
            ({"debug": "D1"}, "debug_only"),
            ({"app": "A1"}, "app_only"),
            ({"app": "A1", "debug": "D1"}, "pending_review"),
            (BOTH, "cross_verified"),
        ]:
            data = self.observation(evidence=ev)
            result = self.record(data)
            self.assertEqual(result["level"], expected)
            self.assertFalse(self.record(data)["saved"])
        again = self.locate()
        self.assertEqual(again["history_count"], 5)
        self.assertFalse(again["reusable_as_answer"])
        self.assertEqual(again["needs_fresh_validation"][:2], ["IDEA Debug", "MuMu 速境 App"])
        self.assertEqual(again["history"][0]["status"], "cross_verified")
        self.assertEqual(self.cli("locate", "--no-graph")["history"][0]["status"], "stale")
        self.assertEqual(self.cli("record", body=self.observation())["level"], "pending_review")
        self.record(self.observation(evidence={"app": "A2", "review": "R1"}), fail=True)

    def test_stale_on_edit_delete_neighbor_and_mismatched_runtime(self):
        self.bind()
        self.record(self.observation())
        self.put(MAIN + "Unrelated.java", "class Unrelated {}")
        summary = self.locate()["history"][0]
        self.assertEqual(summary["status"], "stale")
        self.assertIn("snapshot_changed", summary["reasons"])
        self.assertFalse(summary["publishable"])
        drift = self.cli("locate", "--no-graph", "--runtime", "f" * 64)
        self.assertIn("runtime_unknown_or_changed", drift["history"][0]["reasons"])
        self.put(NEIGHBOR, "class PreviewService {\n public int create() {return 2;}\n}")
        for _ in range(2):
            self.assertIn("source_changed_or_removed", self.locate()["history"][0]["reasons"])
        (self.root / ENTRY).unlink()
        result = self.locate()
        self.assertEqual(result["missing"], ["CourseController#openDay"])
        self.assertIn("scope", result["history"][0]["reasons"])

    def test_drift_blocks_record_and_invalidates_history(self):
        self.bind()
        data = self.observation()
        self.record(data)
        self.put(CONFIG, "test: off")
        self.assertIn("快照", self.record(data, fail=True))
        self.assertIn("config", self.locate()["history"][0]["reasons"])
        self.git("checkout", "-qb", "another")
        self.assertIn("branch", self.locate()["history"][0]["reasons"])

    def test_conflict_is_sticky_until_reverified(self):
        self.bind()
        self.record(self.observation())
        h = self.record(self.observation(finding="不出现卡片"))
        self.assertEqual(h["level"], "conflict")
        h = self.record(self.observation())
        self.assertEqual(h["level"], "conflict")
        self.record(self.observation(resolves=h["id"], evidence={}), fail=True)
        result = self.record(self.observation(resolves=h["id"]))
        self.assertEqual(result["level"], "cross_verified")
        self.assertEqual(self.locate()["history_count"], 4)

    def test_redaction_and_links(self):
        self.bind()
        data = self.observation()
        for change in [
            {"finding": "name@example.invalid"},
            {"test": "https://example.invalid"},
            {"condition": "12345678901"},
            {"finding": "Bearer example"},
            {"raw": "日志"},
            {"dependencies": [".env.test"]},
        ]:
            self.record({**data, **change}, fail=True)
        self.assertFalse((self.folder / "history").exists())
        (self.folder / "history").symlink_to(self.root, target_is_directory=True)
        self.record(data, fail=True)

    def test_missing_graph_keeps_anchors(self):
        self.bind()
        result = self.cli("locate")
        self.assertEqual(result["graph"], "failed_use_source")
        self.assertEqual(result["anchors"], ["CourseController#openDay"])
        self.assertFalse(result["reusable_as_answer"])

    def test_mirror_and_invalidated_edges(self):
        with patch.dict(os.environ, {"HOME": str(self.root), "PMQA_CODEGRAPH": "/not-invoked"}):
            graph = Graph(self.root)

        def cli(*args):
            if args[0] in ("init", "sync"):
                db = graph.source / ".codegraph/codegraph.db"
                db.parent.mkdir(exist_ok=True)
                db.touch()
                return ""
            return json.dumps(
                {
                    "targets": [{"filePath": ENTRY}],
                    args[0]: [{"filePath": NEIGHBOR, "kind": "method", "name": "create"}],
                }
            )

        with patch.object(graph, "run", side_effect=cli) as run:
            files = Map(self.root, self.folder).files
            self.assertEqual(graph.sync(files), "initial")
            self.assertFalse((graph.source / CONFIG).exists())
            self.assertTrue((graph.source / ENTRY).exists())
            anchor = {"path": ENTRY, "symbol": "CourseController#openDay"}
            self.assertEqual(len(graph.neighbors(anchor, files)), 2)
            self.assertEqual(graph.sync(files), "warm")
            graph.neighbors(anchor, files)
            self.assertEqual(run.call_count, 3)
            files.pop(NEIGHBOR)
            self.assertEqual(graph.sync(files), "incremental")
            self.assertFalse((graph.source / NEIGHBOR).exists())
            self.assertEqual(graph.neighbors(anchor, files), [])

    def test_only_issued_writable_runs_belong_to_task(self):
        self.bind()
        data = self.observation()
        other = self.locate()
        for bad in (
            {"run": "0" * 16},
            {"run": other["run"]},
            {"task": other["task"]},
            {"task": "../oops"},
            {"questions": []},
            {"questions": ["Q1", "Q1"]},
            {"review": None},
            {"decision": None},
        ):
            self.record({**data, **bad}, fail=True)
        self.cli("record", "--runtime", "1" * 64, body=data, fail=True)
        self.cli("locate", "--task", "0" * 24, fail=True)
        readonly = self.cli("locate", "--read-only")
        self.assertIsNone(readonly["run"])
        self.assertIsNone(readonly["task"])
        self.assertEqual(self.record(data)["level"], "cross_verified")
        row = self.locate(data["task"])["history"][0]
        self.assertTrue(row["publishable"])
        self.assertFalse(row["reference_only"])
        self.assertIn("different_or_legacy_task", self.locate()["history"][0]["publish_blockers"])
        files = list((self.folder / "tasks").glob("*.json"))
        self.assertNotIn(QUESTION, "".join(f.read_text() for f in files))

    def test_uncertain_review_and_non_cosmetic_changes(self):
        self.bind()
        first = self.record(self.observation())
        wording = self.observation(finding="显示卡片")
        altered = self.record(wording)
        self.assertEqual(altered["compare_with"], first["id"])
        self.assertEqual(self.record(wording), dict(altered, saved=False))
        self.assertEqual(altered["level"], "pending_review")
        same = self.record(self.observation(finding="显示卡片", same_rule_as=first["id"]))
        self.assertEqual(same["level"], "cross_verified")
        self.record(self.observation(finding="显示卡片", same_rule_as=first["id"]), fail=True)
        for diff in (
            {"condition": "条件二"},
            {"decision": dict(DECISION, exception="每天")},
            {"finding": "显示两次共 2 张卡片"},
            {"finding": "显示两张卡片"},
            {"decision": dict(DECISION, result="另一种卡片")},
        ):
            self.assertEqual(
                self.record(self.observation(same_rule_as=same["id"], **diff))["level"], "pending_review"
            )
        self.assertEqual(
            self.record(self.observation(decision=dict(DECISION, effect="no"), finding="隐藏卡片"))[
                "level"
            ],
            "conflict",
        )
        for index, verdict in enumerate(["需限定", "证据不足", "实质冲突"]):
            level = self.record(
                self.observation(case=f"day.check{index}", review={"claims": ["C1"], "verdict": verdict})
            )["level"]
            self.assertEqual(level, "conflict" if index == 2 else "pending_review")

    def test_pre_task_history_cannot_be_republished(self):
        self.bind()
        data = self.observation()
        self.record(data)
        path = self.folder / "history/plan.day.json"
        rows = read(path)
        for field in ("task", "questions", "review", "decision"):
            del rows[0][field]
        path.write_text(json.dumps(rows))
        row = self.locate(data["task"])["history"][0]
        self.assertTrue(row["reference_only"])
        self.assertIn("different_or_legacy_task", row["publish_blockers"])
        self.assertFalse(row["publishable"])
