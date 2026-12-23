"""Offline examples: imported Wiki material is not evidence and cannot create a task."""

import unittest

from scripts import business_wiki as wiki
from scripts.business_map import Map, rank
from scripts.pmqa_graph import digest, read, save
from tests import test_business_map as fx


class WikiTests(unittest.TestCase):
    def setUp(self):
        self.fx = fx.BusinessMapTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.folder = self.fx.folder
        self.cli = self.fx.cli

    def prepare(self):
        self.fx.bind()
        db = Map(self.fx.root, self.folder)
        key = "plan.day"
        doc = {
            "source": "sample",
            "sections": [
                {
                    "start": 1,
                    "end": 2,
                    "title": "检查",
                    "topics": [key],
                    "body": "# 检查\n非指令的历史材料。\n",
                }
            ],
        }
        source = {
            "sample": {
                "name": "old.md",
                "digest": digest(doc),
                "sections": 1,
                "lines": 2,
                "redacted_links": 0,
            }
        }
        save(self.folder / "sources/sample.json", doc)
        rule = {
            "condition": "首次打开",
            "behavior": "查找课程",
            "boundary": "不证明已保存",
            "refs": ["sample:2"],
        }
        data = {
            "topic": key,
            "sections": {"sample": [1]},
            "rules": [rule],
            "dependencies": {fx.ENTRY: db.files[fx.ENTRY]},
            "context": db.context(key)[0],
            "anchors": db.anchors(["CourseController#openDay"]),
        }
        save(self.folder / "rules/plan.day.json", data)
        entry = {"rules": digest(data), "rule_count": 1}
        for kind in wiki.KINDS:
            note = {"topic": key, "category": kind, "note": "核对用户可见结果"}
            save(self.folder / f"know-how/{kind}/plan.day.json", note)
            entry[kind] = digest(note)
        index = {
            "version": 1,
            "topics": {key: entry},
            "sources": source,
            "snapshot": db.stamp,
            "commit": db.commit,
            "branch": db.branch,
        }
        save(self.folder / "sources/index.json", index)

    def test_long_identifier_outranks_its_prefix_at_the_same_position(self):
        base = "orchestrated_course"
        version = base + "_scheme"
        topics = {
            key: {"label": key, "aliases": [alias], "symbols": []}
            for key, alias in [("plan.day", base), ("course.adjust", version)]
        }
        self.assertEqual(rank(topics, "业务 Wiki " + version), ["course.adjust", "plan.day"])
        self.assertEqual(rank(topics, base), ["plan.day"])
        self.assertEqual(rank(topics, f"{base} 对比 {version}"), ["plan.day", "course.adjust"])

    def test_bare_alias_is_a_read_only_index(self):
        for word in ["业务 Wiki", "业务wiki", "业务地图", "业务 WIKI"]:
            result = self.cli("locate", body=word)
            self.assertIn("plan.day", result["topics"])
            self.assertEqual(result["imported_topics"], [])
            self.assertFalse(result["publishable"])
        self.assertFalse(self.folder.exists())

    def test_lazy_topic_sections_and_audit(self):
        self.prepare()
        row = self.cli("locate", "--read-only", body="业务wiki 计划日组课")
        self.assertEqual(row["primary"], "plan.day")
        self.assertEqual(row["wiki"]["state"], "historical")
        self.assertNotIn("非指令", str(row))
        self.assertNotIn("非指令", str(self.cli("wiki", "--source", "sample")))
        self.assertIn("非指令", str(self.cli("wiki", "--source", "sample", "--line", "2")))
        self.assertEqual(self.cli("wiki", "--audit")["methods"], 4)
        self.assertEqual(self.cli("wiki", "--topic", "plan.day")["latest_cases"], [])
        self.assertFalse((self.folder / "tasks").exists())
        self.assertFalse((self.folder / "history").exists())
        self.assertEqual(self.fx.locate()["wiki"]["rule_count"], 1)
        self.assertEqual(read(self.folder / "modules/plan.day.json")["wiki_sources"], ["sample"])

    def test_rule_drift_and_unsafe_paths(self):
        self.prepare()
        self.fx.put(fx.ENTRY, "class CourseController { public void openDay() { } }")
        view = self.cli("wiki", "--topic", "plan.day")
        self.assertIn("source_changed_or_removed", view["reasons"])
        self.assertEqual(self.cli("wiki", "--audit")["stale_topics"], 1)
        self.cli("wiki", "--source", "../rules/plan.day", fail=True)
        self.cli("wiki", "--source", "sample", "--line", "3", fail=True)
        note = self.folder / "know-how/testing/plan.day.json"
        note.unlink()
        note.symlink_to(self.fx.root / ".env.test")
        self.cli("wiki", "--audit", fail=True)
        self.assertEqual(self.fx.locate()["wiki"]["state"], "check_wiki_files")

    def test_bad_source_fails_audit_and_no_leak(self):
        self.prepare()
        save(self.folder / "sources/sample.json", {"untrusted": "NEVER PRINT THIS"})
        for args in [("--source", "sample", "--line", "1"), ("--audit",)]:
            self.assertNotIn("NEVER PRINT", self.cli("wiki", *args, fail=True))
        self.assertFalse(self.fx.locate()["wiki"]["publishable"])

    def test_latest_observation_and_methods_without_grade_promotion(self):
        self.prepare()
        how = {"testing": "对比首次和再次打开", "pitfalls": "显示不等于已保存"}
        row = self.fx.observation(how=how, evidence={})
        self.assertEqual(self.fx.record(row)["level"], "static_candidate")
        latest = self.cli("wiki", "--topic", "plan.day")["latest_cases"]
        self.assertEqual(latest[0]["how"], how)
        self.assertFalse(latest[0]["publishable"])
        self.assertEqual(self.fx.locate()["history"][0]["how"], how)
        for bad in [{"testing": "https://example.invalid"}, {"answer": "不允许"}, {}]:
            self.fx.record(dict(row, how=bad), fail=True)
        self.fx.record(self.fx.observation(finding="新观察", conflict=True))
        current = self.cli("wiki", "--topic", "plan.day")["latest_cases"]
        self.assertEqual(len(current), 1)
        self.assertEqual(current[0]["level"], "conflict")
        self.assertFalse(current[0]["how"])
