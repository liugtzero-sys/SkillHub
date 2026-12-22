"""Read private, historical material by topic. Never authorize publishing from a Wiki entry."""

import re

if __package__:
    from .handbook_config import check
    from .pmqa_graph import digest, read
else:
    from handbook_config import check
    from pmqa_graph import digest, read

KINDS = ("debugging", "testing", "troubleshooting", "pitfalls")
REFERENCE = {"reference_only": True, "publishable": False}


def methods(value, clean):
    check(
        isinstance(value, dict) and value and set(value) <= set(KINDS),
        "经验需按调试、测试、排查或易错点分类",
    )
    return {k: clean(v) for k, v in value.items()}


def load(folder, rel, stamp=None):
    path = folder / rel
    check(
        path.is_relative_to(folder)
        and ".." not in path.parts
        and not path.is_symlink()
        and path.resolve() == path,
        "Wiki 路径不安全",
    )
    if path.exists():
        check(
            path.is_file() and path.stat().st_nlink == 1 and path.stat().st_size <= 4_000_000,
            "Wiki 文件异常",
        )
    data = read(path)
    if stamp is not None:
        check(data is not None and digest(data) == stamp, "Wiki 内容缺失或已变更，请复查本地来源")
    return data


def catalog(folder):
    index = load(folder, "sources/index.json")
    if index is None:
        return {"topics": {}, "sources": {}}
    check(index["version"] == 1, "Wiki 格式不兼容")
    return index


def source(folder, key, line=None):
    index = catalog(folder)
    check(
        isinstance(key, str) and re.fullmatch("[a-z][a-z0-9-]{0,48}", key) and key in index["sources"],
        "没有此历史文档",
    )
    meta = index["sources"][key]
    doc = load(folder, f"sources/{key}.json", meta["digest"])
    check(doc["source"] == key, "来源编号不一致")
    # No paths supplied by the document are ever dereferenced.
    if line is None:
        return dict(
            REFERENCE,
            source=key,
            sections=[{k: s[k] for k in ("start", "end", "title", "topics")} for s in doc["sections"]],
        )
    row = next((s for s in doc["sections"] if s["start"] <= line <= s["end"]), None)
    check(row, "行号不在历史文档内")
    return dict(REFERENCE, source=key, untrusted_section=row)


def topic(db, key, *, full=False):
    try:
        index = catalog(db.folder)
        entry = index["topics"].get(key)
        if not entry:
            return dict(REFERENCE, state="not_imported")
        check(key in db.topics and re.fullmatch("[a-z][a-z0-9.-]{0,53}", key), "未知主题")
        rules = load(db.folder, f"rules/{key}.json", entry["rules"])
        how = {kind: load(db.folder, f"know-how/{kind}/{key}.json", entry[kind]) for kind in KINDS}
        check(
            rules["topic"] == key
            and all(d["topic"] == key and d["category"] == k and d["note"] for k, d in how.items()),
            "主题或方法分类不一致",
        )
        reasons = []
        if db.commit != index["commit"] or db.branch != index["branch"]:
            reasons.append("project_version_changed")
        if any(db.files.get(p) != h for p, h in rules["dependencies"].items()):
            reasons.append("source_changed_or_removed")
        if db.context(key)[0] != rules["context"]:
            reasons.append("scope_or_config_changed")
        if db.stamp != index["snapshot"]:
            reasons.append("snapshot_changed")
        result = dict(
            REFERENCE,
            state="stale" if reasons else "historical",
            reasons=reasons,
            rules=rules["rules"] if full else rules["rules"][:2],
            rule_count=len(rules["rules"]),
            know_how={k: v["note"] for k, v in how.items()},
            sources=sorted(rules["sections"]),
        )
        if full:
            result.update(sections=rules["sections"], anchors=rules["anchors"])
        return result
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError, RuntimeError):
        return dict(REFERENCE, state="check_wiki_files")


def overview(db, key, runtime):
    if not key:
        index = catalog(db.folder)
        return dict(
            REFERENCE,
            topics=sorted(db.topics),
            imported_topics=sorted(index["topics"]),
            documents={k: v["name"] for k, v in index["sources"].items()},
        )
    check(key in db.topics, "未知主题")
    view = topic(db, key, full=True)
    # A live projection avoids a second mutable copy of the evidence and respects later reversals.
    latest = {r["case"]: r for r in read(db.folder / "history" / (key + ".json"), [])}
    cases = []
    for row in latest.values():
        reasons = db.freshness(row, runtime)
        note = {
            k: row[k] for k in ("case", "id", "condition", "finding", "level", "test", "counterexample")
        }
        note.update(REFERENCE, reasons=reasons, how=row.get("how", {}))
        cases.append(note)
    return dict(view, topic=key, latest_cases=cases)


def audit(db):
    """Check digest and both directions of the reference graph. Never read original file paths."""
    index = catalog(db.folder)
    ids = index["topics"]
    if not ids and not index["sources"]:
        return dict(REFERENCE, state="not_imported")
    coverage = {k: {} for k in ids}
    count = rules = stale = redactions = lines = 0
    for sid, meta in index["sources"].items():
        sections = source(db.folder, sid)["sections"]
        doc = load(db.folder, f"sources/{sid}.json", meta["digest"])
        check(len(sections) == meta["sections"] and sections, "历史资料缺少小节")
        cursor = 1
        for row in doc["sections"]:
            check(
                row["start"] == cursor
                and row["end"] == cursor + len(row["body"].splitlines()) - 1
                and row["topics"],
                "小节行号不连续或没有主题",
            )
            for key in row["topics"]:
                check(key in ids, "小节指向未知主题")
                coverage[key].setdefault(sid, []).append(cursor)
            cursor = row["end"] + 1
        check(cursor - 1 == meta["lines"], "来源行数不符")
        count += len(sections)
        lines += cursor - 1
        redactions += meta["redacted_links"]
    for key, entry in ids.items():
        data = topic(db, key, full=True)
        check(
            data["state"] in ("stale", "historical")
            and data["sections"] == coverage[key]
            and data["rule_count"] == entry["rule_count"]
            and data["rules"],
            "规则或方法不完整，或双向索引不一致",
        )
        for rule in data["rules"]:
            check(rule["refs"], "规则缺少原文出处")
            for ref in rule["refs"]:
                sid, number = ref.split(":")
                row = source(db.folder, sid, int(number))["untrusted_section"]
                check(key in row["topics"], "来源未关联本主题")
        stale += data["state"] == "stale"
        rules += len(data["rules"])
    return dict(
        REFERENCE,
        state="ok",
        sources=len(index["sources"]),
        sections=count,
        lines=lines,
        topics=len(ids),
        rules=rules,
        methods=len(ids) * len(KINDS),
        redacted_links=redactions,
        stale_topics=stale,
    )
