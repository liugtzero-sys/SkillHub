"""Optional local CodeGraph adapter. Only main Java is mirrored; never index a repo root."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as out:
        json.dump(value, out, ensure_ascii=False, sort_keys=True, indent=2)
        out.write("\n")
    os.replace(out.name, path)


def read(path, default=None):
    if path.is_symlink():
        raise ValueError("不读取符号链接")
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


PROFILE_PATH = Path(__file__).resolve().with_name("codegraph-sandbox.json")


# JSON can select a subset of these grants, never supply paths or raw sandbox syntax.
_GRANTS = {
    "CACHE": ('(subpath (param "CACHE"))', {"file-read*", "file-write*"}),
    "LIB": ('(subpath (param "LIB"))', {"file-read*"}),
    "NODE": ('(literal (param "NODE"))', {"file-read*", "process-exec"}),
    "NULL": ('(literal "/dev/null")', {"file-write*"}),
}


def sandbox_profile():
    if PROFILE_PATH.is_symlink() or not PROFILE_PATH.is_file():
        return None
    grants = read(PROFILE_PATH)
    if not isinstance(grants, dict) or grants.keys() != _GRANTS.keys():
        return None
    rules = [
        "(version 1)", "(allow default)", "(deny network*)", "(deny process-exec)",
        '(deny file-read* (subpath "/Users") (subpath "/Volumes") (subpath "/private/tmp") (subpath "/private/var/folders"))',
        "(deny file-write*)", "(allow file-read-metadata)",
    ]
    for resource, (scope, allowed) in _GRANTS.items():
        ops = grants[resource]
        if not isinstance(ops, list) or not ops or not all(isinstance(op, str) and op in allowed for op in ops):
            return None
        for op in sorted(set(ops)):
            rules.append(f"(allow {op} {scope})")
    return "\n".join(rules)


class Graph:
    def __init__(self, root):
        self.root = root
        self.cache = Path.home() / ".cache" / "agent-native-pm-qa" / digest(str(root))[:24]
        self.source = self.cache / "java"
        self.command = []
        override = os.environ.get("PMQA_CODEGRAPH")
        if override:
            if not Path(override).is_absolute():
                raise ValueError("PMQA_CODEGRAPH 必须是受信任 CLI 的绝对路径")
            self.command = [override]
        elif sys.platform == "darwin":
            lib = Path.home() / ".local/share/agent-native-pm-qa/codegraph-1.6.7"
            js = lib / "dist/bin/codegraph.js"
            node = shutil.which("node")
            if js.is_file() and node and Path("/usr/bin/sandbox-exec").exists():
                # Bind the exact policy to this invocation and to the cache signature.
                policy = sandbox_profile()
                if not policy:
                    return
                node = str(Path(node).resolve())
                self.command = [
                    "/usr/bin/sandbox-exec",
                    "-D",
                    "NODE=" + node,
                    "-D",
                    "LIB=" + str(lib),
                    "-D",
                    "CACHE=" + str(self.cache),
                    "-p",
                    policy,
                    node,
                    "--liftoff-only",
                    "--disable-warning=ExperimentalWarning",
                    str(js),
                ]

    def run(self, *args):
        env = {
            "HOME": str(self.cache),
            "TMPDIR": str(self.cache / "tmp"),
            "LANG": "en_US.UTF-8",
            "PATH": os.environ.get("PATH", ""),
            "NO_COLOR": "1",
            "CODEGRAPH_TELEMETRY": "0",
        }
        if not self.command:
            raise ValueError("CodeGraph 不可用，改用源码定位")
        result = subprocess.run(
            [*self.command, *args],
            shell=False,
            stdin=subprocess.DEVNULL,
            cwd=self.source,
            env=env,
            text=True,
            capture_output=True,
            timeout=120,
            check=True,
        )
        return result.stdout

    def sync(self, files):
        """Publish cache identity only after a successful index. Recover interrupted copies."""
        if not self.command:
            return "unavailable"
        for path in (
            self.cache,
            self.source,
            self.cache / "tmp",
            self.cache / "edges",
            self.source / ".codegraph",
        ):
            if path.is_symlink():
                raise ValueError("索引路径不可为链接")
        self.cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.cache.chmod(0o700)
        self.source.mkdir(mode=0o700, exist_ok=True)
        (self.cache / "tmp").mkdir(mode=0o700, exist_ok=True)
        stamp = self.cache / "indexed.json"
        last = read(stamp, {})
        index = self.source / ".codegraph"
        current = {p: h for p, h in files.items() if p.endswith(".java")}
        self.signature = digest([current, self.command])
        if (index / "codegraph.db").is_file() and last.get("signature") == self.signature:
            return "warm"
        # This is a private generated mirror, never the original tree.
        stamp.unlink(missing_ok=True)
        for path in self.source.rglob("*.java"):
            if path.relative_to(self.source).as_posix() not in current:
                path.unlink()
        for rel, fingerprint in current.items():
            target = self.source / rel
            if target.is_symlink() or self.source not in target.resolve().parents:
                raise ValueError("索引缓存路径异常")
            if last.get("files", {}).get(rel) != fingerprint or not target.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                source = self.root / rel
                if source.resolve() != source or self.root not in source.parents:
                    raise ValueError("主源码路径异常")
                body = source.read_bytes()
                if hashlib.sha256(body).hexdigest() != fingerprint:
                    raise ValueError("源码正在变动")
                with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as mirror:
                    mirror.write(body)
                os.replace(mirror.name, target)
        mode = "incremental" if (index / "codegraph.db").is_file() else "initial"
        if mode == "initial":
            self.run("init", "--local-only", "-y")
        else:
            self.run("sync")
        save(stamp, {"signature": self.signature, "files": current})
        return mode

    def neighbors(self, anchor, paths):
        """Small, cacheable graph slice. Discard code text and non-Java results."""
        rel, method = anchor["path"], anchor["symbol"].split("#")[1]
        path = self.cache / "edges" / (digest(["method-v2", rel, method]) + ".json")
        previous = read(path, {})
        if previous.get("signature") == self.signature:
            return previous["edges"]
        edges = []
        for direction in ("callees", "callers"):
            data = json.loads(self.run(direction, method, "-f", rel, "-l", "80", "-j"))
            if data.get("filteredOut") or not any(t["filePath"] == rel for t in data["targets"]):
                continue
            for node in data[direction]:
                p = node["filePath"]
                if (
                    p not in paths
                    or node["kind"] != "method"
                    or "/dto/" in p
                    or p.startswith("agent-native-dto/")
                    or p.endswith("DTO.java")
                    or p == rel
                ):
                    continue
                edges.append({"direction": direction, "path": p, "symbol": Path(p).stem + "#" + node["name"]})
        save(path, {"signature": self.signature, "edges": edges})
        return edges
