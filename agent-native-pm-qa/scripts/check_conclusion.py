"""Offline checks for one plain-text cell. Never echo the input or truncate it."""

import argparse
import json
import re
import sys

POINT = re.compile(r"([1-9][0-9]*)\. +(.+)")
NON_TEXT = re.compile(
    r"```|~~~|\t|[|｜│┌┐└┘]|!\[|\]\(|https?://|data:image/|\*\*|`|\bwww\."
    r"|<\s*/?\s*(?:img|table|svg|canvas|picture|iframe|a)\b"
    r"|(?:参见|见|如|详见)(?:下|上|附)?(?:图|表)(?:所示|[一二三四五六七八九十0-9]|[\s，。；：、]|$)"
    r"|(?:下图|上图|下表|上表|附图|附表)(?:所示|显示|可见|中|为准|[\s，。；：、]|$)",
    re.IGNORECASE,
)
PLACEHOLDER = re.compile(
    r"^(?:详见.*|参见.*|同上|见上文|待补充|待确认|略|是的?|否|可以|不可以|不能|不会|会|不一定|已解决|已确认|暂无|[.。…-]+)[。！.!]*$"
)


VAGUE = re.compile(
    r"(?:满足|符合)(?:相关|相应)?(?:条件|要求)(?:后|时)?[，,]?(?:系统)?(?:将|会)?按(?:相应|相关|对应|既定)?(?:规定|规则|逻辑)(?:进行)?处理[。！.!]*$"
)
NEGATIVE = re.compile(r"不(?=会|能|可以|允许|支持|显示|更新|保存|生效|改变|生成|触发|推荐|展示|需要)")


def opposite(lines):
    # Keep the full context across points; compare shorter sentences only inside their own point.
    statements = {}
    for n, body in lines:
        full = re.sub(r"\s", "", body).replace(",", "，").rstrip("。；！？;")
        statements[None, full] = n
        for sentence in re.split(r"[。；！？;]", full):
            if sentence:
                statements[n, sentence] = n
    for (scope, text), n in statements.items():
        for token in NEGATIVE.finditer(text):
            # Negating an earlier condition is not the same as negating its outcome.
            if re.search(r"[，。；！？;]|时|之后|之前|的情况下", text[token.end() :]):
                continue
            affirmative = text[: token.start()] + text[token.end() :]
            match = statements.get((scope, affirmative))
            if match:
                raise ValueError(f"第 {match}、{n} 行的同一判断相反，先核实结果或补全不同前提")


def check(text):
    if "\t" in text or any(c in text for c in "\u200b\u200c\u200d\ufeff"):
        raise ValueError("正文含制表符或隐藏字符，请核对纯文本")
    if not text.strip():
        raise ValueError("正文为空")
    lines = []
    expected = 1
    for line_no, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        if NON_TEXT.search(line):
            raise ValueError(f"第 {line_no} 行含图表、链接或格式标记，请改成独立可读的文字")
        match = POINT.fullmatch(line.strip())
        if not match or match[1] != str(expected):
            raise ValueError(f"第 {line_no} 行应为“{expected}. 正文”，每个要点独占一行")
        body = match[2].strip()
        lines.append((line_no, body))
        if (
            VAGUE.fullmatch(body)
            or PLACEHOLDER.fullmatch(body)
            or not re.search(r"[\w\u4e00-\u9fff]", body)
        ):
            raise ValueError(f"第 {line_no} 行只有占位、指代或简答，请补上对象、条件与结果")
        if re.match(
            r"^(?:#{1,6} |[-*] |\d+\.\d+[、 ]+(?:何时|什么|如何|为什么|第|修改|确认|当|用户|系统))", body
        ):
            raise ValueError(f"第 {line_no} 行含嵌套标题或编号，请拆成独立要点")
        expected += 1
    opposite(lines)
    return expected - 1


def review(text):
    """Editorial prompts only. Short, long, or technical answers can be justified."""
    count = check(text)
    notes = []
    if count > 4 or len(text.strip()) > 220:
        notes.append("整格偏长：先核对子问覆盖，删减非必要背景和长例，不截断规则。")
    seen = set()
    for n, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        body = POINT.fullmatch(raw.strip())[2].strip()
        if body in seen:
            raise ValueError(f"第 {n} 行与前文重复，请合并")
        seen.add(body)
        if len(body) > 95 or body.count("；") > 2:
            notes.append(f"第 {n} 行包含较多信息：能否改成一个判断，或拆开不同结果？")
        if len(body) < 10 or re.search(
            r"^(?:它|该值|此时|这个|上述|符合条件|确认后|默认处理)|正常情况下|有效信息|满足要求|按(?:对应|相关|相应)规则|重新点击一次就可以|每周[一二三四五六七]练",
            body,
        ):
            notes.append(f"第 {n} 行：读者能分清对象、前提、具体操作和最后状态吗？")
        if re.search(
            r"兜底|落库|召回|命中|链路|入参|字段|快照|\bAgent\s*\d+|[a-z]+_[a-z]+|本次实测|本次测试|测试账号|日志(?:已经|证实|显示)|样本|断点|MuMu|IDEA Debug",
            body,
            re.IGNORECASE,
        ):
            notes.append(f"第 {n} 行：删去取证过程，把内部术语换成用户能看见的动作或结果。")
        if re.search(r"一定会|一律|只要.+就|必然|全部都会", body):
            notes.append(f"第 {n} 行：核实这是充分条件，不能把建议、个例或最低要求说成保证。")
    return count, notes


def expected_claims(questions):
    if not isinstance(questions, dict) or not questions:
        raise ValueError("缺少子问与主张对照清单")
    expected = set()
    for q, claims in questions.items():
        if not re.fullmatch(r"Q[1-9]\d{0,2}[a-z]?", q) or not isinstance(claims, list) or not claims:
            raise ValueError("每个子问至少需一个已核实的主张")
        for c in claims:
            if not isinstance(c, str) or not re.fullmatch(r"C[1-9]\d{0,3}", c) or (q, c) in expected:
                raise ValueError("主张编号无效或重复")
            expected.add((q, c))
    return expected


def coverage(packet):
    """Check a private claim-to-point crosswalk against the exact final cell, without storing it."""
    if (
        not isinstance(packet, dict)
        or set(packet) != {"text", "questions", "checks"}
        or not isinstance(packet["text"], str)
    ):
        raise ValueError("覆盖检查需要最终正文 text、子问与主张 questions、逐项核对 checks")
    count, notes = review(packet["text"])
    bodies = [
        POINT.fullmatch(line.strip())[2].strip() for line in packet["text"].splitlines() if line.strip()
    ]
    questions, checks = packet["questions"], packet["checks"]
    if not isinstance(checks, list) or not checks:
        raise ValueError("缺少子问或逐项核对清单")
    expected = expected_claims(questions)
    seen, points, decisions = set(), set(), {}
    fields = {"q", "claim", "point", "condition", "action", "result", "rule", "effect"}
    for n, row in enumerate(checks, 1):
        if (
            not isinstance(row, dict)
            or set(row) != fields
            or type(row["point"]) is not int
            or not 1 <= row["point"] <= count
            or not all(isinstance(row[k], str) and row[k].strip() for k in fields - {"point"})
            or row["effect"] not in ("yes", "no", "conditional")
            or not re.fullmatch("[a-z][a-z0-9.-]{0,53}", row["rule"])
        ):
            raise ValueError(f"第 {n} 项缺少有效子问、主张、要点、判据或结果方向")
        pair = row["q"], row["claim"]
        if pair not in expected:
            raise ValueError(f"第 {n} 项无对应子问或主张")
        point = row["point"]
        if not all(
            re.search(r"(?<![不未没])" + re.escape(row[k]), bodies[point - 1])
            for k in ("condition", "action", "result")
        ):
            raise ValueError(f"第 {point} 点未保留所列条件、动作或结果原词，请先补齐")
        if row["effect"] == "yes" and re.search(r"不会|不可以|不允许|不能|不支持", row["result"]):
            raise ValueError(f"第 {point} 点结果含否定词，与肯定方向不符，请复核")
        key = tuple(re.sub(r"\s+", "", row[k]) for k in ("condition", "action", "rule"))
        if key in decisions and decisions[key] != row["effect"]:
            raise ValueError(f"第 {point} 点与相同前提和动作的结果方向不一致，请先核实")
        decisions[key] = row["effect"]
        seen.add(pair)
        points.add(point)
    if expected != seen or len(points) != count:
        raise ValueError("有主张漏答或要点无依据，请逐项对照原问")
    return count, notes


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("覆盖清单中有重复的字段或子问")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--coverage", action="store_true", help="从标准输入校验子问、主张和最终正文的 JSON 对照清单"
    )
    args = parser.parse_args()
    try:
        if args.coverage:
            count, notes = coverage(json.load(sys.stdin, object_pairs_hook=unique))
        else:
            count, notes = review(sys.stdin.read())
    except ValueError as exc:
        sys.exit(str(exc) if type(exc) is ValueError else "输入格式无效")
    scope = "格式与所列主张覆盖" if args.coverage else "格式"
    print(f"{count} 个要点，{scope}初检通过。仍需逐点核实内容和覆盖范围。")
    for note in notes:
        print("复读提示：" + note)
