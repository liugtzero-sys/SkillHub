"""Patch one owned section in an existing UTF-8 file. No cloud dependency."""

import os
import re
import stat
import tempfile
from pathlib import Path

if __package__:
    from .handbook_config import check
    from .pmqa_graph import digest
else:
    from handbook_config import check
    from pmqa_graph import digest


def read_file(path):
    check(path.resolve(strict=True) == path and path.is_file(), "文档应为已有普通文件，不经过链接")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as file:
        info = os.fstat(file.fileno())
        check(
            stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid(),
            "不写入硬链接、特殊文件或他人文件",
        )
        text = file.read().decode("utf-8")
    check("\0" not in text, "文档需为 UTF-8 纯文字")
    return text, info


def patch_section(original, kind, wanted, receipt):
    title = wanted[0][1]
    md = kind == "md"
    pattern = re.compile(r"^(#{1,6})[ \t]+(.+?)\s*$" if md else r"^()【(.+)】\s*$")
    check(
        all(not pattern.fullmatch(line) and len(line.splitlines()) == 1 for _, line in wanted),
        "段落不能嵌入其他小标题或换行",
    )
    bom = "\ufeff" if original.startswith("\ufeff") else ""
    text = original[len(bom) :]
    nl = "\r\n" if "\r\n" in text else "\n"
    heading = "## " + title if md else "【" + title + "】"
    new = (nl * 2).join([heading, *(line for _, line in wanted[1:])]) + nl * 2
    headers = []
    offset = 0
    for line in text.splitlines(keepends=True):
        match = pattern.fullmatch(line.strip())
        if match:
            headers.append((offset, len(match[1]), match[2]))
        offset += len(line)
    hits = [start for start, _, name in headers if name == title]
    check(len(hits) <= 1, "同名章节不唯一，不修改")
    if not hits:
        check(not receipt, "原章节已移动或改名，禁止重复追加")
        pad = "" if not text or text.endswith(nl * 2) else nl if text.endswith(nl) else nl * 2
        return "append", original + pad + new, digest(new)
    start = hits[0]
    end = next((pos for pos, depth, _ in headers if pos > start and depth <= 2), len(text))
    old = text[start:end]
    if old.rstrip("\r\n") == new.rstrip("\r\n"):
        return "unchanged", original, digest(old)
    check(receipt and receipt["anchor"] == digest(old), "本地章节非本工具维护或有人改动，保留原文")
    return "replace", bom + text[:start] + new + text[end:], digest(new)


def local_revision(journal, text, info):
    # Identical bytes in a replaced file do not identify our previous write.
    return digest([journal.binding, text, info.st_dev, info.st_ino, info.st_ctime_ns])


def publish_local(target, wanted, baseline, apply, preview_revision, recheck, journal):
    path = Path(target.folder) / target.ref
    original, info = read_file(path)
    operation, updated, anchor = patch_section(original, target.kind, wanted, baseline)
    revision = local_revision(journal, original, info)
    result = {"revision": revision, "operation": operation}
    if not apply:
        return result, None
    check(preview_revision == revision, "本地文档、目标或草稿与预览不一致，需重读")
    recheck()
    if operation != "unchanged":
        check(info.st_mode & stat.S_IWUSR, "本地文档只读")
        fd, name = tempfile.mkstemp(dir=path.parent)
        tmp = Path(name)
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(updated.encode("utf-8"))
                out.flush()
                os.fchmod(out.fileno(), stat.S_IMODE(info.st_mode) & 0o777)
                written = os.fstat(out.fileno())
            current, now = read_file(path)
            check(
                current == original and now.st_ino == info.st_ino and now.st_ctime_ns == info.st_ctime_ns,
                "文档被其他人修改，请重新预览",
            )
            journal.prepare(revision)
            # Saving the intent can take time. Do not overwrite edits made while it was saved.
            latest = path.stat(follow_symlinks=False)
            check(
                os.path.samestat(now, latest) and now.st_ctime_ns == latest.st_ctime_ns,
                "文档被其他人修改，请重新预览",
            )
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    current, now = read_file(path)
    if operation == "unchanged":
        matches = local_revision(journal, current, now) == revision
    else:
        matches = os.path.samestat(written, now)
    check(current == updated and matches, "文档回读不一致，先核对，不盲重试")
    result["revision"] = local_revision(journal, updated, now)
    return result, anchor
