"""Local navigation and anonymized observations for Agent Native. Never performs a business action."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

if __package__:
    from . import business_wiki, qa_task
    from .handbook_config import load, resolve
    from .pmqa_graph import Graph, digest, read, save
else:
    import business_wiki
    import qa_task
    from handbook_config import load, resolve
    from pmqa_graph import Graph, digest, read, save

CATALOG = Path(__file__).resolve().parents[1] / "references/topics.json"
SCHEMA = 2
ID = r"[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*"
SYMBOL = r"[A-Za-z_]\w*(?:#[A-Za-z_]\w*)?"
GATES = {
    "reusable_as_answer": False,
    "needs_fresh_validation": ["IDEA Debug", "MuMu 速境 App", "independent_review"],
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def git(root, *args):
    return subprocess.check_output(["git", "--no-optional-locks", "-C", root, *args], text=True)


def inventory(root, previous):
    """Only hash allowlisted inputs. Catch moves, dirty files and deletions without reading .env."""
    paths = git(
        root,
        "ls-files",
        "-z",
        "-co",
        "--exclude-standard",
        "--",
        "*.java",
        "pom.xml",
        "*/pom.xml",
        "*/src/main/resources/*",
        "AGENTS.md",
        ".biz-docs/*.md",
        "docs/项目总览.md",
        "docs/业务范围定位核对-*.md",
    )
    files, stats, layers = {}, {}, {}
    for p in sorted(set(paths.split("\0")) - {""}):
        f = root / p
        if not (
            ("/src/main/java/" in p and p.endswith(".java"))
            or f.name == "pom.xml"
            or (
                "/src/main/resources/" in p
                and f.suffix
                in {".yml", ".yaml", ".properties", ".xml", ".sql", ".json", ".md", ".st", ".txt"}
            )
            or p == "AGENTS.md"
            or p.startswith((".biz-docs/", "docs/"))
        ):
            continue
        if f.name.startswith(".") or not f.is_file() or f.resolve() != f:
            continue
        s = f.stat()
        stats[p] = [s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]
        if previous.get("stats", {}).get(p) == stats[p] and "imports" in previous:
            files[p] = previous["files"][p]
            if p in previous["imports"]:
                layers[p] = previous["imports"][p]
        else:
            data = f.read_bytes()
            files[p] = hashlib.sha256(data).hexdigest()
            if p.endswith(".java"):
                layers[p] = sorted(
                    set(
                        re.findall(
                            r"^import (?:static )?com\.speediance\.agentnative\.(\w+)\.",
                            data.decode(errors="replace"),
                            re.MULTILINE,
                        )
                    )
                )
    return files, stats, layers


def clean(value, size=180):
    # This is a backstop, not a substitute for manual de-identification.
    require(
        isinstance(value, str)
        and 0 < len(value.strip()) <= size
        and not re.search(
            r"[\x00-\x1f@`<>/\\]|\d{7}|[a-z0-9_=-]{32}|password|token|secret|api.key|cookie|"
            r"authorization|bearer|github_pat|凭据|密钥|密码|手机号|账号|姓名|\b(select|insert|update|delete)\b",
            value,
            re.IGNORECASE,
        ),
        "仅接受短脱敏摘要；不要写标识、链接、日志、SQL 或凭据",
    )
    return value.strip()


def strings(values, limit=12):
    require(
        isinstance(values, list) and len(values) <= limit and all(isinstance(v, str) for v in values),
        "需要短字符串列表",
    )
    return list(dict.fromkeys(values))


def valid_id(value):
    require(isinstance(value, str) and len(value) <= 54 and re.fullmatch(ID, value), "无效主题或规则编号")
    return clean(value, 54)


def rank(topics, question):
    text = re.sub(r"\s+", "", question.casefold())
    scores = {}
    for key, row in topics.items():
        terms = {
            t.casefold() for t in [row["label"], *row["aliases"], *row["symbols"]] if t.casefold() in text
        }
        hits = [t for t in terms if not any(t != u and t in u for u in terms)]
        if hits:
            # Keep query order; break a capped-score tie at the same offset by specificity.
            scores[key] = (
                sum(min(8, len(t)) ** 2 for t in hits),
                -min(text.index(t) for t in hits),
                max(len(t) for t in hits),
            )
    # Scores order search only. Even one exact match cannot settle the scope.
    return sorted(scores, key=scores.get, reverse=True)


class Map:
    def __init__(self, root, folder):
        self.root, self.folder = root, folder
        old = read(folder / "manifest.json", {})
        require(old.get("schema", SCHEMA) == SCHEMA, "地图版本不同；先备份迁移，不覆盖")
        self.files, stats, layers = inventory(root, old)
        self.java = defaultdict(list)
        for p in self.files:
            if p.endswith(".java"):
                self.java[Path(p).stem].append(p)
        require(self.java, "找不到 src/main/java 主源码")
        self.local = read(folder / "local-topics.json", {})
        self.topics = {
            k: {
                "label": label,
                "aliases": aliases.split(),
                "symbols": [],
                "keywords": keywords.split(),
                "related": near.split(),
                "docs": docs.split(),
            }
            for k, label, aliases, keywords, near, docs in read(CATALOG)
        }
        for k, addition in self.local.items():
            valid_id(k)
            base = self.topics.setdefault(
                k,
                {
                    "label": addition["label"],
                    "aliases": [],
                    "symbols": [],
                    "keywords": [],
                    "related": [],
                    "docs": [],
                },
            )
            for field in ("aliases", "symbols", "related"):
                base[field] = list(dict.fromkeys(base[field] + addition[field]))
        self.branch = git(root, "rev-parse", "--abbrev-ref", "HEAD").strip()
        self.commit = git(root, "rev-parse", "HEAD").strip()
        self.stamp = digest([SCHEMA, self.files, self.branch, self.commit, self.topics])
        self.manifest = {
            "schema": SCHEMA,
            "branch": self.branch,
            "commit": self.commit,
            "snapshot": self.stamp,
            "files": self.files,
            "stats": stats,
            "imports": layers,
        }
        self.phase = (
            "cold"
            if not old
            else "warm"
            if old["snapshot"] == self.stamp and "imports" in old
            else "refresh"
        )
        self.changed = sum(
            old.get("files", {}).get(p) != self.files.get(p)
            for p in set(old.get("files", {})) | set(self.files)
        )
        self.text = {}

    def overview(self):
        base = self.folder
        if self.phase == "warm" and all(
            (base / f).is_file() for f in ("architecture.json", "business-index.json")
        ):
            return
        packages, modules, controllers, imports = Counter(), Counter(), [], Counter()
        for p in self.files:
            if p.endswith("/pom.xml"):
                modules[str(Path(p).parent)] = 0
        for paths in self.java.values():
            for p in paths:
                module, tail = p.split("/src/main/java/", 1)
                modules[module] += 1
                pkg = tail.split("/agentnative/")[-1].split("/")[:-1]
                packages[".".join(pkg[:2])] += 1
                if pkg:
                    for target in self.manifest["imports"].get(p, []):
                        if target != pkg[0]:
                            imports[pkg[0] + " -> " + target] += 1
                if p.endswith("Controller.java"):
                    controllers.append(p)
        save(
            base / "architecture.json",
            dict(
                snapshot=self.stamp,
                modules=modules,
                packages=packages,
                controllers=controllers,
                top_imports_by_file_count=dict(imports.most_common(25)),
                hints=[p for p in self.files if p.endswith(".md") and "/src/" not in p],
                level="static_inventory",
                **GATES,
            ),
        )
        save(
            base / "business-index.json",
            dict(snapshot=self.stamp, topics=self.topics, level="navigation_only", **GATES),
        )
        save(base / "manifest.json", self.manifest)

    def candidates(self, row):
        # On a fresh machine no project symbols are distributed with the Skill.
        hits = {}
        for name in self.java:
            if not name.endswith(
                ("Controller", "Service", "Agent", "Router", "Manager", "Processor", "Decider", "Scheduler")
            ):
                continue
            for query in row["keywords"]:
                parts = query.split(":")
                if all(t in name.casefold() for t in parts):
                    hits[name] = max(
                        hits.get(name, 0),
                        3 * len(parts) + 2 * name.endswith("Controller") + name.endswith("Service"),
                    )
        return sorted(hits, key=hits.get, reverse=True)[:10]

    def anchors(self, symbols):
        found = []
        for symbol in symbols:
            cls, _, method = symbol.partition("#")
            for p in self.java.get(cls, []):
                if p not in self.text:
                    self.text[p] = (self.root / p).read_text(encoding="utf-8", errors="replace")
                body = self.text[p]
                pattern = (
                    r"^[ \t]*(?:public|private|protected|static|final|default)\s+[^;{}=()]*?\b"
                    + re.escape(method)
                    + r"\s*\("
                    if method
                    else r"\b(?:class|interface|enum|record)\s+" + re.escape(cls) + r"\b"
                )
                for match in re.finditer(pattern, body, re.MULTILINE):
                    found.append(
                        {
                            "symbol": symbol,
                            "path": p,
                            "line_hint": 1 + body.count("\n", 0, match.start()),
                            "sha256": self.files[p],
                        }
                    )
        return found

    def discover(self, data):
        require(
            set(data) <= {"topic", "label", "aliases", "symbols", "related", "retire"}, "不支持的主题字段"
        )
        key = valid_id(data["topic"])
        symbols = strings(data["symbols"])
        require(
            symbols and all(re.fullmatch(SYMBOL, s) and self.anchors([s]) for s in symbols),
            "新词必须有可定位的源码锚点",
        )
        aliases = [clean(t, 30) for t in strings(data["aliases"])]
        related = strings(data.get("related", []))
        require(aliases and all(k in self.topics and k != key for k in related), "缺少别名或相邻主题不存在")
        label = self.topics[key]["label"] if key in self.topics else clean(data["label"], 36)
        row = self.local.setdefault(key, {"label": label, "aliases": [], "symbols": [], "related": []})
        retired = strings(data.get("retire", []))
        require(
            all(s in row["symbols"] and not self.anchors([s]) for s in retired), "只能替换已失效的旧锚点"
        )
        row["symbols"] = [s for s in row["symbols"] if s not in retired]
        for k, values in [("aliases", aliases), ("symbols", symbols), ("related", related)]:
            row[k] = list(dict.fromkeys(row[k] + values))
        save(self.folder / "local-topics.json", self.local)
        return dict(topic=key, next="locate", level="navigation_only", **GATES)

    def locate(self, question, topic, runtime, no_graph, read_only=False, task=None):
        if not read_only:
            self.overview()
        ranked = rank(self.topics, question)
        key = topic or (ranked[0] if ranked else None)
        require(not key or key in self.topics, "未知主题，先用 discover 登记")
        run = None
        if not read_only:
            task, run = qa_task.register(self.folder, task, key, self.stamp, runtime)
        result = dict(
            snapshot=self.stamp,
            task=task,
            run=run,
            phase=self.phase,
            changed=self.changed,
            primary=key,
            candidates=ranked[:6],
            graph="not_requested",
            **GATES,
        )
        if not key:
            return dict(
                result,
                handbook={"state": "unmatched", "pending": 0, "needs_evidence": 0},
                next="inspect_index_and_source" if read_only else "inspect_index_and_source_then_discover",
            )
        row = self.topics[key]
        anchors = self.anchors(row["symbols"])
        missing = [s for s in row["symbols"] if not any(a["symbol"] == s for a in anchors)]
        edges = []
        if not no_graph and not read_only:
            try:
                graph = Graph(self.root)
                result["graph"] = graph.sync(self.files)
                if graph.command:
                    methods = list(
                        {(a["path"], a["symbol"]): a for a in anchors if "#" in a["symbol"]}.values()
                    )
                    for a in methods[:2]:
                        for e in graph.neighbors(a, self.files):
                            edges.append(dict(e, anchor=a["symbol"]))
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
                result["graph"] = "failed_use_source"
                edges = []
        rel = "modules/" + key + ".json"
        path = self.folder / rel
        tile = dict(
            topic=key,
            label=row["label"],
            snapshot=self.stamp,
            level="static_candidate",
            anchors=anchors,
            missing=missing,
            class_candidates=self.candidates(row) if missing or not anchors else [],
            graph_available=result["graph"] in ("warm", "initial", "incremental"),
            edges=edges,
            related=row["related"],
            hints=[p for p in self.files if p.startswith(".biz-docs/") and Path(p).name[:2] in row["docs"]],
            **GATES,
        )
        wiki = business_wiki.topic(self, key)
        if wiki.get("sources"):
            tile["wiki_sources"] = wiki["sources"]
        if not read_only and read(path) != tile:
            save(path, tile)
        history = read(self.folder / "history" / (key + ".json"), [])
        latest = {}
        for item in history:
            latest[item["case"]] = item
        observations = []
        for item in sorted(latest.values(), key=lambda x: x["time"], reverse=True)[:6]:
            reasons = self.freshness(item, runtime, tile if not read_only else None)
            blockers = self.blockers(item, runtime, task, reasons)
            if read_only:
                blockers.append("read_only")
            summary = {
                f: item[f]
                for f in ("id", "case", "condition", "finding", "test", "counterexample", "level", "time")
            }
            observations.append(
                dict(
                    summary,
                    status="stale" if reasons else item["level"],
                    reasons=reasons,
                    reference_only=bool(blockers),
                    publishable=not blockers,
                    publish_blockers=blockers,
                    questions=item.get("questions", []),
                    decision=item.get("decision"),
                    how=item.get("how", {}),
                )
            )
        if read_only:
            result.update(
                read_only=True, current_anchors=anchors, class_candidates=tile["class_candidates"]
            )
        # Optional delivery is derived offline; it must never block source navigation.
        handbook = {"pending": 0, "needs_evidence": 0}
        try:
            status, target = resolve(self.root, load(), key)
            handbook.update(status)
            if target:
                # Only an actual attempted write opens a pending operation. Never infer work from history.
                pending = read(self.folder / "handbook-pending.json", {})
                receipts = read(self.folder / "handbook-receipts.json", {})
                index = {item["id"]: item for item in latest.values()}
                for route, op in pending.items():
                    if op["destination"] != target.destination or op["topic"] != key:
                        continue
                    if receipts.get(route, {}).get("operation_id") == op["operation_id"]:
                        continue
                    waiting = any(
                        i not in index or self.blockers(index[i], runtime, op["task"])
                        for i in op["entries"]
                    )
                    handbook["needs_evidence" if waiting else "pending"] += 1
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            handbook = {"state": "check_config_or_receipts", "pending": 0, "needs_evidence": 0}
        return dict(
            result,
            module=None if read_only else rel,
            related=row["related"],
            anchors=[a["symbol"] for a in anchors],
            missing=missing,
            edge_count=len(edges),
            history_count=len(history),
            handbook=handbook,
            history=observations,
            wiki=wiki,
            next="check_scope_against_source" if anchors else "rediscover_anchors",
        )

    def context(self, key):
        # Use the current symbol set of this topic AND its adjacent topics. Include newly added or removed paths.
        keys = [key] + self.topics[key]["related"]
        symbols = [s for k in keys for s in self.topics[k]["symbols"]]
        paths = {p for s in symbols for p in self.java.get(s.partition("#")[0], [])}
        configs = {
            p: h for p, h in self.files.items() if "/src/main/resources/" in p or p.endswith("pom.xml")
        }
        return {
            "branch": self.branch,
            "config": digest(configs),
            "scope": digest([symbols, sorted(paths)]),
            "docs": digest({p: h for p, h in self.files.items() if p.endswith(".md")}),
        }, paths

    def stale(self, item, runtime):
        ctx, _ = self.context(item["topic"])
        reasons = [k for k, v in ctx.items() if item["context"].get(k) != v]
        if any(self.files.get(p) != h for p, h in item["dependencies"].items()):
            reasons.append("source_changed_or_removed")
        if item["evidence"] and (item["runtime"] != runtime or not runtime):
            reasons.append("runtime_unknown_or_changed")
        return reasons

    def freshness(self, item, runtime, tile=None):
        reasons = self.stale(item, runtime)
        if item.get("snapshot") != self.stamp:
            reasons.append("snapshot_changed")
        if item.get("graph_edges"):
            if tile is None:
                tile = read(self.folder / "modules" / (item["topic"] + ".json"), {})
            if not tile.get("graph_available") or item["graph_edges"] != digest(tile.get("edges", [])):
                reasons.append("graph_changed_or_unavailable")
        return reasons

    def blockers(self, item, runtime, task, reasons=None):
        blocked = list(self.freshness(item, runtime) if reasons is None else reasons)
        if not task or item.get("task") != task:
            blocked.append("different_or_legacy_task")
        elif not qa_task.registered(self.folder, item, runtime):
            blocked.append("unregistered_run")
        if (
            item["level"] != "cross_verified"
            or not runtime
            or item["runtime"] != runtime
            or set(item["evidence"]) != {"app", "debug", "review"}
            or not item.get("decision")
            or not item.get("questions")
            or (item.get("review") or {}).get("verdict") != "支持"
        ):
            blocked.append("not_verified")
        return blocked

    def record(self, data, runtime):
        required = {
            "topic",
            "task",
            "questions",
            "snapshot",
            "run",
            "case",
            "condition",
            "finding",
            "test",
            "counterexample",
            "dependencies",
            "evidence",
        }
        require(
            required
            <= set(data)
            <= required | {"conflict", "resolves", "decision", "review", "same_rule_as", "how"},
            "记录字段不完整或有额外内容",
        )
        key = valid_id(data["topic"])
        tile = read(self.folder / "modules" / (key + ".json"), {})
        require(
            data["snapshot"] == self.stamp == tile.get("snapshot") and tile.get("anchors"),
            "快照过期或无锚点，重新 locate 并核验",
        )
        require(re.fullmatch("[a-f0-9]{16}", data["run"]), "请使用本次定位的匿名批次号")
        require(
            qa_task.registered(self.folder, data, runtime), "批次未登记或不属于本题、本主题或当前运行条件"
        )
        questions = qa_task.questions(data["questions"])
        case = valid_id(data["case"])
        fields = {k: clean(data[k]) for k in ("condition", "finding", "test", "counterexample")}
        ev = data["evidence"]
        codes = {"debug": "D", "app": "A", "review": "R"}
        require(
            isinstance(ev, dict)
            and set(ev) <= set(codes)
            and all(re.fullmatch(codes[k] + r"[1-9]\d{0,3}", v) for k, v in ev.items()),
            "仅允许本题脱敏证据编号",
        )
        require("review" not in ev or set(ev) == set(codes), "缺本次 Debug 或 App 证据，不能标记已复核")
        require(type(data.get("conflict", False)) is bool, "conflict 必须为布尔值")
        decision, review = qa_task.judgment(data, clean)
        level = (
            "cross_verified"
            if len(ev) == 3 and runtime and review["verdict"] == "支持"
            else "pending_review"
            if len(ev) >= 2
            else "debug_only"
            if "debug" in ev
            else "app_only"
            if "app" in ev
            else "static_candidate"
        )
        context, paths = self.context(key)
        deps = strings(data["dependencies"], 45)
        require(
            deps and all(p in self.files for p in deps) and any(p.endswith(".java") for p in deps),
            "需声明实际核查的源码路径",
        )
        paths.update(deps)
        paths.update(e["path"] for e in tile["edges"])
        path = self.folder / "history" / (key + ".json")
        history = read(path, [])
        item = dict(
            topic=key,
            case=case,
            task=data["task"],
            questions=questions,
            decision=decision,
            review=review,
            run=data["run"],
            snapshot=self.stamp,
            commit=self.commit,
            context=context,
            runtime=runtime,
            dependencies={p: self.files[p] for p in paths},
            graph_edges=digest(tile["edges"]) if tile["graph_available"] else None,
            evidence=ev,
            **fields,
        )
        if "how" in data:
            item["how"] = business_wiki.methods(data["how"], clean)
        same = data.get("same_rule_as")
        identity = digest([item, data.get("conflict", False), data.get("resolves"), same])[:20]
        previous = next((h for h in reversed(history) if h["case"] == case), None)
        baseline = next(
            (h for h in reversed(history) if h["case"] == case and h["level"] == "cross_verified"), None
        )

        def response(status, saved):
            result = dict(id=identity, task=item["task"], level=status, saved=saved, **GATES)
            if (
                status == "pending_review"
                and baseline
                and review
                and review["verdict"] == "支持"
                and runtime
            ):
                result.update(compare_with=baseline["id"], next="review_rule_difference")
            return result

        duplicate = next((h for h in history if h["id"] == identity), None)
        if duplicate:
            require(previous and previous["id"] == identity, "本记录已被后续裁决替代，请回读最新结果")
            return response(duplicate["level"], False)
        if same is not None:
            require(
                baseline
                and same == baseline["id"]
                and "resolves" not in data
                and not data.get("conflict")
                and level == "cross_verified"
                and not self.stale(baseline, runtime),
                "仅可引用同条件下已复核的旧判断",
            )
            item["same_rule_as"] = same
        if "resolves" in data:
            require(
                previous
                and previous["level"] == "conflict"
                and previous["run"] != item["run"]
                and data["resolves"] == previous["id"]
                and level == "cross_verified"
                and not data.get("conflict"),
                "解决冲突需引用最新冲突并重新双验和复核",
            )
            item["resolves"] = previous["id"]
        elif (
            data.get("conflict")
            or (previous and previous["level"] == "conflict")
            or (review and review["verdict"] == "实质冲突")
        ):
            level = "conflict"
        elif baseline and level == "cross_verified" and not self.stale(baseline, runtime):
            level = qa_task.compare(baseline, item, same)
        if previous:
            item["previous"] = previous["id"]
        history.append(dict(item, id=identity, time=datetime.now(UTC).isoformat(), level=level))
        save(path, history)
        return response(level, True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["locate", "discover", "record", "wiki"])
    parser.add_argument("--topic")
    parser.add_argument("--audit", action="store_true", help="wiki：离线核对资料、规则和经验的完整性")
    parser.add_argument("--source", help="wiki：按历史来源编号查看小节目录")
    parser.add_argument("--line", type=int, help="wiki：仅读取该原始行所在的小节")
    parser.add_argument("--task", help="同题再次定位时复用首次 locate 返回的任务号")
    parser.add_argument(
        "--read-only", action="store_true", help="locate in memory; do not touch the graph or write files"
    )
    parser.add_argument("--no-graph", action="store_true")
    parser.add_argument("--runtime", help="SHA256 of the non-sensitive effective runtime comparison tuple")
    args = parser.parse_args()
    require(
        args.task is None or args.action == "locate", "仅 locate 接受 --task；record 在 JSON 里传任务号"
    )
    require(args.runtime is None or re.fullmatch("[0-9a-f]{64}", args.runtime), "运行指纹需为 SHA256")
    require(
        args.action == "wiki" or (args.source is None and args.line is None and not args.audit),
        "仅 wiki 支持 --source、--line 和 --audit",
    )
    if args.action != "wiki":
        text = sys.stdin.read(32769).strip()
        require(0 < len(text) <= 32768, "通过标准输入传入脱敏短问或 JSON")
    root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").strip()).resolve()
    require(
        (root / "pom.xml").is_file() and (root / "agent-native-server").is_dir(),
        "请在 Agent Native Git 项目内运行",
    )
    folder = root / ".agent-knowledge"
    require(
        not git(root, "ls-files", "--", ".agent-knowledge") and not folder.is_symlink(),
        "知识目录不可受 Git 跟踪或为链接",
    )
    require(
        not any((folder / p).is_symlink() for p in (".gitignore", "modules", "history", "tasks")),
        "知识目录不可使用链接",
    )
    if (
        args.action == "locate"
        and not args.topic
        and not args.task
        and re.fullmatch(r"业务\s*(?:地图|wiki)", text, re.IGNORECASE)
    ):
        args.action = "wiki"
    if args.action == "wiki":
        require(args.line is None or args.source, "带行号需指定来源")
        require(not (args.source and args.topic), "一次只查主题或来源")
        if args.audit:
            require(not args.topic and args.source is None, "完整性检查不指定主题和来源")
            result = business_wiki.audit(Map(root, folder))
        elif args.source is not None:
            result = business_wiki.source(folder, args.source, args.line)
        else:
            result = business_wiki.overview(Map(root, folder), args.topic, args.runtime)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if args.read_only:
        require(args.action == "locate", "只读模式仅支持 locate 或 wiki")
        result = Map(root, folder).locate(
            text, args.topic, args.runtime, True, read_only=True, task=args.task
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    os.umask(0o077)
    folder.mkdir(exist_ok=True, mode=0o700)
    require(folder.stat().st_mode & 0o077 == 0, "知识目录必须仅本用户可访问")
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        ignore = folder / ".gitignore"
        if not ignore.exists():
            with ignore.open("x") as f:
                f.write("*\n")
        require(ignore.read_text().strip() == "*", "请先核对知识目录的本地忽略规则")
        db = Map(root, folder)
        if args.action == "locate":
            result = db.locate(text, args.topic, args.runtime, args.no_graph, task=args.task)
        else:
            data = json.loads(text)
            require(isinstance(data, dict), "需要 JSON 对象")
            result = db.record(data, args.runtime) if args.action == "record" else db.discover(data)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        os.close(fd)


if __name__ == "__main__":
    try:
        main()
    except (
        KeyError,
        ValueError,
        OSError,
        TypeError,
        AttributeError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as e:
        message = str(e) if type(e) is ValueError else type(e).__name__
        sys.exit("业务地图未完成：" + message + "；保留已有历史，回查源码。")
