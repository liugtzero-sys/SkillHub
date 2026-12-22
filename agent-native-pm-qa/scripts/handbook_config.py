"""Offline, project-scoped routing. Never open a destination while locating a question."""

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

if __package__:
    from .pmqa_graph import digest
else:
    from pmqa_graph import digest

CONFIG = Path.home() / ".config/agent-native-pm-qa/handbook.json"


def check(ok, message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    result = dict(pairs)
    check(len(result) == len(pairs), "配置含重复字段、篇名或业务主题")
    return result


def load():
    if not CONFIG.exists() and not CONFIG.is_symlink():
        return {}
    for path in (CONFIG.parent, CONFIG):
        check(
            not path.is_symlink() and path.stat().st_uid == os.getuid() and not path.stat().st_mode & 0o077,
            "个人绑定需本人所有、目录 700、文件 600 且不是链接",
        )
    check(CONFIG.is_file(), "个人绑定不是普通文件")
    data = json.loads(CONFIG.read_text(encoding="utf-8"), object_pairs_hook=unique)
    check(isinstance(data, dict), "个人绑定需为 JSON 对象")
    return data


@dataclass(frozen=True)
class Target:
    provider: str
    folder: str
    name: str
    ref: str
    kind: str

    @property
    def destination(self):
        return digest([self.provider, self.folder, self.ref, self.kind])


def label(value):
    return (
        isinstance(value, str) and value.strip() == value and 0 < len(value) <= 200 and value.isprintable()
    )


def resolve(root, cfg, topic=None):
    """Return public status and, only on an exact match, the private destination."""
    check(type(cfg.get("enabled", False)) is bool, "enabled 只能为 true 或 false")
    if not cfg.get("enabled"):
        return {"state": "disabled"}, None
    check(label(cfg.get("project")) and Path(cfg["project"]).is_absolute(), "请绑定项目绝对路径")
    if cfg["project"] != str(root):
        return {"state": "other_project"}, None
    provider, folder = cfg.get("provider"), cfg.get("folder")
    check(provider in ("feishu", "local") and label(folder), "请选择 feishu 或 local 并填写目录")
    cloud = provider == "feishu"
    token = re.compile(r"[A-Za-z0-9]{12,50}")
    if cloud:
        check(label(cfg.get("folder_name")) and token.fullmatch(folder), "需飞书文件夹名称和唯一标识")
    else:
        check(Path(folder).is_absolute() and ".." not in Path(folder).parts, "请指定本地目录绝对路径")
        check(
            not {".git", ".agent-knowledge"}.intersection(Path(folder).parts), "不能把内部目录作为文档目录"
        )
    docs, routes = cfg.get("documents"), cfg.get("routes")
    check(isinstance(docs, dict) and docs and isinstance(routes, dict) and routes, "缺少文档清单或主题映射")
    targets, refs = {}, set()
    for name, item in docs.items():
        kind = cfg.get("type")
        if isinstance(item, dict):
            kind, item = item.get("type", kind), item.get("target")
        check(label(name) and label(item), "篇名和目标不能为空")
        if cloud:
            check(
                kind == "docx" and token.fullmatch(item) and item != folder, "需飞书 docx 云文档及有效标识"
            )
        else:
            check(
                kind in ("md", "txt")
                and not item.startswith(".")
                and "/" not in item
                and "\\" not in item
                and Path(item).suffix.lower() == "." + kind,
                "仅允许目录直属的 .md 或 .txt 文件，类型需与扩展名一致",
            )
        identity = item if cloud else item.casefold()
        check(identity not in refs, "同一文档不能绑定多个篇名")
        refs.add(identity)
        targets[name] = Target(provider, folder, name, item, kind)
    for key, name in routes.items():
        check(
            re.fullmatch(r"[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*", key) and name in targets,
            "主题需唯一且指向清单内篇名",
        )
    if topic is None:
        return {"state": "ready", "provider": provider, "documents": len(docs), "routes": len(routes)}, None
    if topic not in routes:
        return {"state": "unmatched"}, None
    target = targets[routes[topic]]
    return {"state": "matched", "provider": provider, "document": target.name, "type": target.kind}, target
