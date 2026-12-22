"""Local task/run provenance and structured judgments. No raw question or evidence payloads."""

import re
import secrets

if __package__:
    from .handbook_config import check
    from .pmqa_graph import read, save
else:
    from handbook_config import check
    from pmqa_graph import read, save


def task_file(folder, task):
    check(isinstance(task, str) and re.fullmatch("[a-f0-9]{24}", task), "请使用本题 locate 返回的任务号")
    directory = folder / "tasks"
    check(not directory.is_symlink(), "任务目录不可使用链接")
    return directory / (task + ".json")


def register(folder, task, key, stamp, runtime):
    """Only a writable locate issues a run. Multiple runs can belong to one question."""
    identity = secrets.token_hex(12) if task is None else task
    path = task_file(folder, identity)
    runs = read(path) if task else {}
    check(isinstance(runs, dict) and (task or not path.exists()), "任务号未登记，请重新定位")
    run = secrets.token_hex(8)
    runs[run] = {"topic": key, "snapshot": stamp, "runtime": runtime}
    save(path, runs)
    return identity, run


def registered(folder, item, runtime):
    task, run = item.get("task"), item.get("run")
    if not task or not isinstance(run, str):
        return False
    runs = read(task_file(folder, task), {})
    saved = runs.get(run)
    return bool(
        saved
        and saved["topic"] == item["topic"]
        and saved["snapshot"] == item["snapshot"]
        and (not saved["runtime"] or not runtime or saved["runtime"] == runtime)
    )


def questions(values):
    check(
        isinstance(values, list)
        and 1 <= len(values) <= 64
        and all(isinstance(x, str) and re.fullmatch(r"Q[1-9]\d{0,2}[a-z]?", x) for x in values)
        and len(set(values)) == len(values),
        "请关联本题不重复的子问编号，如 Q1、Q2a",
    )
    return sorted(values)


def judgment(data, clean):
    decision = data.get("decision")
    if decision is not None:
        check(
            isinstance(decision, dict)
            and set(decision) == {"action", "result", "effect", "exception"}
            and decision["effect"] in ("yes", "no", "conditional"),
            "判断需含动作、结果、方向和例外",
        )
        decision = {k: clean(v) for k, v in decision.items()}
    review = data.get("review")
    if "review" in data["evidence"]:
        check(
            isinstance(review, dict)
            and set(review) == {"claims", "verdict"}
            and review["verdict"] in ("支持", "需限定", "证据不足", "实质冲突"),
            "复核编号需同时登记主张和复核结论",
        )
        claims = review["claims"]
        check(
            isinstance(claims, list)
            and 1 <= len(claims) <= 64
            and all(isinstance(c, str) and re.fullmatch(r"C[1-9]\d{0,3}", c) for c in claims)
            and len(set(claims)) == len(claims),
            "主张编号不完整或重复",
        )
        check(decision or review["verdict"] != "支持", "正式裁决需要结构化判断")
    else:
        check(review is None, "缺少复核证据编号")
    return decision, review


def compare(previous, item, same_rule_as):
    """Never promote uncertain text by fuzzy similarity; distinguish disagreement from rewording."""
    old, new = previous.get("decision"), item["decision"]
    if not old:
        # Pre-upgrade rows have no structured judgment. They cannot authorize this task.
        return (
            "cross_verified"
            if previous["condition"] == item["condition"] and previous["finding"] == item["finding"]
            else "pending_review"
        )
    if not new:
        return "pending_review"
    if previous["condition"] != item["condition"] or old["exception"] != new["exception"]:
        return "pending_review"
    if old["action"] != new["action"] or old["result"] != new["result"]:
        return "pending_review"
    if old["effect"] != new["effect"]:
        return "conflict" if {old["effect"], new["effect"]} == {"yes", "no"} else "pending_review"
    before, after = previous["finding"], item["finding"]
    if before == after:
        return "cross_verified"
    # Obvious reversals must not be laundered by reusing a structured decision.
    if any(
        text[: m.start()] + text[m.end() :] == other
        for text, other in ((before, after), (after, before))
        for m in re.finditer(r"[不未没]", text)
    ):
        return "conflict"
    # An explicit rewording is not sufficient when quantities, negatives or priority words differ.
    markers = (
        r"\d+(?:\.\d+)?%?|[零一二两三四五六七八九十百千万]+(?=次|天|周|月|张|小时|分钟|秒|个|节)|"
        r"不|未|没|无|仅|只|必须|可能|优先|至少|最多|超过|小于|大于|包括|除非|之前|之后|始终|一定"
    )
    if same_rule_as == previous["id"] and re.findall(markers, before) == re.findall(markers, after):
        return "cross_verified"
    return "pending_review"
