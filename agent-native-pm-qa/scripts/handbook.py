"""Publish one reviewed plain-language section, never the map or the table. Default: preview only."""

import argparse
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

if __package__:
    from .business_map import Map, git, require, valid_id
    from .check_conclusion import NON_TEXT
    from .handbook_config import load, resolve
    from .handbook_journal import Journal
    from .handbook_local import publish_local
    from .pmqa_graph import digest, read, save
else:
    from business_map import Map, git, require, valid_id
    from check_conclusion import NON_TEXT
    from handbook_config import load, resolve
    from handbook_journal import Journal
    from handbook_local import publish_local
    from pmqa_graph import digest, read, save

PRIVATE = re.compile(
    r"[\x00-\x1f@`<>\\]|\d{7}|[a-zA-Z0-9_=-]{24,}|(?:\d{1,3}\.){3}\d{1,3}|"
    r"密码|密钥|手机号|凭据|日志原文|令牌|bearer|authorization|cookie|github_pat|"
    r"\.agent-knowledge|\.java\b|\b(?:MuMu|Debug|SQL|traceId|userId|token)\b",
    re.IGNORECASE,
)


def section(data):
    require(
        set(data) == {"task", "topic", "entries", "heading", "paragraphs"},
        "请提供本题任务号、主题、记录编号、标题和段落",
    )
    valid_id(data["topic"])
    refs, title, body = data["entries"], data["heading"], data["paragraphs"]
    require(
        isinstance(refs, list)
        and 1 <= len(refs) == len(set(refs)) <= 32
        and all(re.fullmatch("[a-f0-9]{20}", x) for x in refs),
        "请关联本题 record 返回的编号",
    )
    require(isinstance(title, str) and 3 <= len(title) <= 60, "小标题应简明稳定")
    require(isinstance(body, list) and 1 <= len(body) <= 24, "请按业务步骤分段")
    for line in [title, *body]:
        require(
            isinstance(line, str)
            and line == line.strip()
            and 0 < len(line) <= 400
            and not PRIVATE.search(line)
            and not NON_TEXT.search(line),
            "仅限脱敏的纯文字短段，请移除标识、链接、图表及技术材料",
        )
    require(len(set(body)) == len(body), "请合并重复段落")
    return [("h1", title)] + [("p", line) for line in body]


def verified(db, data, runtime):
    key = data["topic"]
    require(isinstance(runtime, str) and re.fullmatch(r"[a-f0-9]{64}", runtime), "缺少有效运行指纹")
    history = read(db.folder / "history" / (key + ".json"), [])
    latest = {item["case"]: item for item in history}
    rows = {item["id"]: item for item in latest.values()}
    cases = set()
    for identity in data["entries"]:
        item = rows.get(identity)
        require(item and item["topic"] == key, "本题规则已被替代或不存在，先回读最新记录")
        blockers = db.blockers(item, runtime, data["task"])
        require(not blockers, "非本题当前有效的双端复核记录，禁止发布：" + ",".join(blockers))
        cases.add(item["case"])
    return cases


def cli(*args, body=None):
    proc = subprocess.run(
        ["lark-cli", *args, "--as", "user"],
        input=body,
        text=True,
        capture_output=True,
        timeout=40,
        check=False,
    )
    require(proc.returncode == 0, "飞书调用失败，核对权限或回读实际状态，不盲重试")
    reply = json.loads(proc.stdout)
    require(
        reply.get("ok") is True or ("ok" not in reply and reply.get("code") == 0),
        "飞书返回未确认，重新读取",
    )
    return reply["data"]


def sharing(token, kind):
    result = cli("drive", "+permission-get-setting", "--token", token, "--type", kind)["permission_public"]
    return result["external_access_entity"], result["link_share_entity"]


def fetch(token, name):
    doc = cli("docs", "+fetch", "--doc", token, "--detail", "with-ids")["document"]
    require(
        doc["document_id"] == token and type(doc["revision_id"]) is int and doc["revision_id"] > 0,
        "目标文档或版本不一致",
    )
    require(not doc.get("has_more") and not doc.get("truncated"), "文档未完整读取，不判断为缺少章节")
    blocks = list(ET.fromstring("<root>" + doc["content"] + "</root>"))
    require(blocks and blocks[0].tag == "title" and "".join(blocks[0].itertext()) == name, "篇名与绑定不符")
    return doc["revision_id"], blocks


def plan(blocks, wanted, receipt):
    """Only modify an unchanged, previously read-back section. Never overwrite human blocks."""
    matches = [
        i
        for i, block in enumerate(blocks)
        if block.tag in ("h1", "h2", "h3", "h4", "h5", "h6")
        and "".join(block.itertext()).strip() == wanted[0][1]
    ]
    require(len(matches) <= 1, "同名小节不唯一，先人工对照")
    if not matches:
        require(not receipt, "原章节已移动或改名，不追加副本")
        return ["append"]
    i = matches[0]
    end = next((j for j in range(i + 1, len(blocks)) if blocks[j].tag == "h1"), len(blocks))
    group = blocks[i:end]
    require(
        group[0].tag == "h1"
        and all(x.tag == "p" for x in group[1:])
        and all(not len(x) and x.get("id") and set(x.attrib) == {"id"} for x in group),
        "已有丰富内容、子节或格式，保留原文，改为人工核对",
    )
    current = [(x.tag, x.text or "") for x in group]
    if current == wanted:
        return []
    require(
        receipt
        and receipt["content"] == digest(current)
        and receipt["anchor"] == digest(group[0].get("id")),
        "已有章节非本工具维护或已被改动，请逐段核对",
    )
    return ["block_replace", "--start-block-id", group[0].get("id"), "--end-block-id", group[-1].get("id")]


def membership(target):
    """Check direct membership by immutable folder id, not a global title search."""
    page, seen, matches = [], set(), []
    while True:
        result = cli("drive", "files", "list", "--folder-token", target.folder, "--page-size", "200", *page)
        matches.extend(x for x in result["files"] if x["name"] == target.name or x["token"] == target.ref)
        if result.get("has_more") is False:
            break
        token = result.get("next_page_token")
        require(token and token not in seen and len(seen) < 100, "目录未读完，不能确认归属")
        seen.add(token)
        page = ["--page-token", token]
    require(
        len(matches) == 1
        and matches[0]["name"] == target.name
        and matches[0]["token"] == target.ref
        and matches[0]["type"] == target.kind
        and matches[0].get("parent_token", target.folder) == target.folder,
        "飞书文档已移动、重名或类型不符，停止该篇同步",
    )


def publish_feishu(target, wanted, baseline, apply, preview_revision, recheck, journal, accepted_external):
    membership(target)
    doc, name, parent = target.ref, target.name, target.folder
    revision, blocks = fetch(doc, name)
    action = plan(blocks, wanted, baseline)
    permissions = [sharing(parent, "folder"), sharing(doc, "docx")]
    external = any(
        a != "closed" or b not in ("closed", "tenant_readable", "tenant_editable") for a, b in permissions
    )
    result = {
        "document_revision": revision,
        "revision": digest([journal.binding, revision, permissions]),
        "external_or_unknown": external,
        "operation": action[0] if action else "unchanged",
    }
    if not apply:
        return result, None
    require(preview_revision == result["revision"], "目录、版本、权限或文稿与预览不一致，请重读")
    require(not external or accepted_external, "存在外部访问或范围不明，未经本人明确同意不得发布")
    require(
        all(
            a in ("open", "closed")
            and b in ("closed", "tenant_readable", "tenant_editable", "anyone_readable")
            for a, b in permissions
        ),
        "访问范围未知或允许外部编辑，停止同步",
    )
    recheck()
    if action:
        require(permissions == [sharing(parent, "folder"), sharing(doc, "docx")], "文档权限已变化，请复查")
        membership(target)
        xml = "".join(f"<{tag}>{text.replace('&', '&amp;')}</{tag}>" for tag, text in wanted)
        journal.prepare(result["revision"])
        cli(
            "docs",
            "+update",
            "--doc",
            doc,
            "--revision-id",
            str(revision),
            "--command",
            *action,
            "--doc-format",
            "xml",
            "--content",
            "-",
            body=xml,
        )
        new_rev, blocks = fetch(doc, name)
        require(new_rev > revision and not plan(blocks, wanted, baseline), "回读不一致，不重试、不回滚")
        result["document_revision"] = new_rev
        result["revision"] = digest([journal.binding, new_rev, permissions])
        membership(target)
    heading = next(x for x in blocks if x.tag == "h1" and x.text == wanted[0][1])
    return result, digest(heading.get("id"))


def deliver(
    root,
    folder,
    data,
    config,
    runtime,
    apply=False,
    accepted_external=False,
    preview_revision=None,
    check_config=False,
):
    status, target = resolve(root, config, data.get("topic"))
    require(status["state"] != "other_project", "目录绑定不属于本项目")
    if not target:
        return dict(status, operation="skipped", confirmed=False)
    wanted = section(data)
    key = data["topic"]

    def recheck():
        if check_config:
            require(load() == config, "个人绑定发生变化，请重新检查")
        db = Map(root, folder)
        if target.provider == "local":
            dest = Path(target.folder) / target.ref
            require(
                not dest.is_relative_to(root) or str(dest.relative_to(root)) not in db.files,
                "业务文档与项目源码或地图输入冲突，需使用独立目录",
            )
        return verified(db, data, runtime)

    cases = recheck()
    path = folder / "handbook-receipts.json"
    receipts = read(path, {})
    # Preserve Feishu's legacy section key. A new destination owns a separate set of receipts.
    route = digest([target.folder, target.ref, data["heading"]])
    baseline = receipts.get(route)
    for other, rec in receipts.items():
        if (
            rec.get("destination") == target.destination
            and rec["topic"] == key
            and cases.intersection(rec["cases"])
        ):
            require(other == route, "发现同一规则的旧章节，先核对归属与标题")
    if baseline:
        require(
            baseline["topic"] == key and set(baseline["cases"]) <= cases, "不可覆盖未纳入本次复核的既有规则"
        )
    journal = Journal(folder, route, target, data, cases, wanted, receipts)
    args = (target, wanted, baseline, apply, preview_revision, recheck, journal)
    if target.provider == "local":
        result, anchor = publish_local(*args)
    else:
        result, anchor = publish_feishu(*args, accepted_external)
    result.update(status, confirmed=False)
    if not apply:
        return result
    receipts[route] = journal.receipt(result, anchor, baseline)
    save(path, receipts)
    journal.finish()
    return dict(result, confirmed=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--status", action="store_true", help="离线检查开关、绑定与可选主题，不访问文档")
    parser.add_argument("--topic", help="仅与 --status 一起检查业务主题")
    parser.add_argument("--runtime")
    parser.add_argument("--confirmed-revision", help="核对目录归属及预览后填写该次 revision 摘要")
    parser.add_argument("--apply", action="store_true", help="仅在核实目录、授权与内容之后使用")
    parser.add_argument(
        "--accept-external", action="store_true", help="仅本人明确接受本次外部可读范围后使用"
    )
    args = parser.parse_args()
    os.umask(0o077)
    require(not args.topic or args.status, "仅 --status 支持 --topic")
    require(not args.status or not args.apply, "自检不能与写入同时使用")
    root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").strip()).resolve()
    config = load()
    status, _ = resolve(root, config, args.topic)
    if args.status:
        if status.get("provider") == "feishu":
            status["cli_installed"] = bool(shutil.which("lark-cli"))
        return status
    if status["state"] != "ready":
        return dict(status, operation="skipped", confirmed=False)
    raw = sys.stdin.read(32769)
    require(len(raw) <= 32768, "请缩小到单个主题")
    data = json.loads(raw)
    valid_id(data["topic"])
    status, target = resolve(root, config, data["topic"])
    if not target:
        return dict(status, operation="skipped", confirmed=False)
    if args.apply:
        require(
            re.fullmatch(r"[a-f0-9]{64}", args.confirmed_revision or ""), "请先预览，传入对应 revision 摘要"
        )
    folder = root / ".agent-knowledge"
    require(
        not git(root, "ls-files", "--", ".agent-knowledge")
        and not folder.is_symlink()
        and not any((folder / name).is_symlink() for name in ("history", "modules", "tasks", ".gitignore"))
        and folder.stat().st_mode & 0o077 == 0
        and (folder / ".gitignore").read_text().strip() == "*",
        "本机地图未就绪或不安全",
    )
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        return deliver(
            root,
            folder,
            data,
            config,
            args.runtime,
            args.apply,
            args.accept_external,
            args.confirmed_revision,
            check_config=True,
        )
    finally:
        os.close(fd)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except (
        ValueError,
        KeyError,
        OSError,
        TypeError,
        AttributeError,
        ET.ParseError,
        subprocess.SubprocessError,
    ) as e:
        sys.exit(
            "业务文档未确认："
            + (str(e) if type(e) is ValueError else type(e).__name__)
            + "。保留本机记录，先回读。"
        )
