"""Read-only Apollo Portal adapter for Agent Native. No raw response logging."""
import http.client
import ipaddress
import json
import os
import re
import subprocess
import sys
from typing import Any
from urllib.parse import urlsplit

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

APP = "agent-native"
NS = "application"
ENVIRONMENTS = {"DEV", "TEST", "FAT", "UAT"}
CLUSTERS = {"local", "dev", "test", "uat", "fat", "default"}
SERVICE = "agent-native-pm-qa.apollo"
LIMIT = 2 * 1024 * 1024
READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True)
server = FastMCP("agent-native-apollo", log_level="ERROR")
KEYS = frozenset("""
adaptive.adjust.preset.course.enabled adaptive.review.enable
agent.ai.capability-routing.routes.food.canary.percent agent.ai.food-shadow.enabled
agent.ai.food-recognition.type-router.enabled agent.ai.azure-openai.enabled
pipeline.enabled spring.ai.gemini.enabled agent.trace.diagnostic.enabled
agent.ai.intent-self-hosted.enabled agent.ai.intent-self-hosted.timeout-ms
agent.ai.intent-self-hosted.temperature agent.ai.intent-self-hosted.max-tokens
agent.create-plan-route.enabled agent.create-plan-route.threshold
agent.create-plan-route.gm-threshold agent.create-plan-route.gm-ultra-new-course-enabled
agent.create-plan-route.goal-v2.enabled agent.create-plan-route.goal-v2.threshold
agent.create-plan-route.goal-v2.gm-threshold agent.create-plan-route.metadata-extract.enabled
agent.create-plan-route.pre-card-thinking.enabled agent.create-plan-route.process-route.enabled
agent.create-plan-route.process-route.infer-enabled agent.create-plan-route.process-route.strict
agent.create-plan-route.service-card.max-attempts agent.create-plan-route.service-card.timeout-seconds
agent.create-plan-route.current-week-courses.max-attempts
agent.create-plan-route.current-week-courses.timeout-seconds
agent.create-plan-route.week-retry.max-attempts agent.dispatch.parallel-intent-language-enabled
agent.goal-intake.one-rm-training-window-days agent.goal-v2.freetext-route.enabled
agent.memory.edit.model-timeout-ms agent.prompt-cache.intent.enabled
agent.renewal-plan.max-weeks agent.renewal-plan.timeout-seconds
agent.renewal-plan.week-generation.max-concurrency agent.summary.plan-turn-llm-enabled
agent.testing.simulated-time-enabled agent.update-plan-route.plan-info-mock.enabled
agent.update-plan-route.current-week-courses.timeout-seconds
agent.update-plan-route.service-card.timeout-seconds knowledge.base.enable-rerank
""".split())


class Problem(Exception):
    """Only fixed diagnostic codes may be exposed to the client."""


def endpoint():
    try:
        raw = os.environ.get("APOLLO_PORTAL", "")
        url = urlsplit(raw)
        if not re.fullmatch(r"https?://[A-Za-z0-9.-]+(?::[0-9]{1,5})?/?", raw):
            raise Problem("invalid_portal")
        if url.scheme == "http":
            if os.getenv("APOLLO_ALLOW_HTTP_ORIGIN") != raw:
                raise Problem("http_not_approved")
            address = ipaddress.IPv4Address(url.hostname)
            if not any(address in ipaddress.ip_network(net) for net in
                       ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
                raise Problem("http_not_private")
        if url.port == 0 or not url.hostname:
            raise Problem("invalid_portal")
        return url
    except ValueError:
        raise Problem("invalid_portal") from None


def credential(url):
    token = os.getenv("APOLLO_OPENAPI_TOKEN", "")
    if not token and sys.platform == "darwin":
        # Use the validated origin as one argument; never inherit MCP I/O or secrets.
        account = url.geturl().removesuffix("/") + "/" + APP
        argv = ["/usr/bin/security", "find-generic-password", "-s", SERVICE,
                "-a", account, "-w"]
        try:
            result = subprocess.run(
                argv, shell=False, env={"PATH": "/usr/bin:/bin"}, cwd="/",
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                timeout=12, text=True, encoding="ascii", close_fds=True)
            if result.returncode == 0:
                token = result.stdout.strip()
        except (OSError, subprocess.TimeoutExpired, UnicodeError):
            pass
    if not re.fullmatch(r"[!-~]{8,1024}", token):
        raise Problem("credential_unavailable")
    return token


TARGETS_PATH = f"apps/{APP}/envclusters"
RELEASE_PATHS = {
    (env, cluster): f"envs/{env}/apps/{APP}/clusters/{cluster}/namespaces/{NS}/releases/latest"
    for env in ENVIRONMENTS for cluster in CLUSTERS
}
ALLOWED_PATHS = frozenset([TARGETS_PATH, *RELEASE_PATHS.values()])


def get(path, *, origin):
    # Defense in depth: reject any path outside the service contract before credential lookup.
    if path not in ALLOWED_PATHS:
        raise Problem("path_not_allowed")
    url = endpoint()
    if url != origin:
        raise Problem("portal_changed")
    cls = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    conn = cls(url.hostname, url.port, timeout=8)
    try:
        conn.request("GET", "/openapi/v1/" + path,
                     headers={"Authorization": credential(url), "Accept": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise Problem(f"http_{response.status}")
        data = response.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise Problem("response_too_large")
        return json.loads(data)
    except (OSError, http.client.HTTPException):
        raise Problem("connection_failed") from None
    except (ValueError, RecursionError):
        raise Problem("invalid_response") from None
    finally:
        conn.close()


def targets(origin):
    rows = get(TARGETS_PATH, origin=origin)
    if not isinstance(rows, list):
        raise Problem("invalid_envclusters")
    pairs = set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("clusters"), list):
            raise Problem("invalid_envclusters")
        env = row.get("env")
        if isinstance(env, str) and env in ENVIRONMENTS:
            for cluster in row["clusters"]:
                if isinstance(cluster, str) and cluster in CLUSTERS:
                    pairs.add((env, cluster))
    return sorted(pairs)


@server.tool(annotations=READ)
def apollo_status() -> dict[str, Any]:
    """Offline check of Portal settings and allowed keys. No secret lookup or network."""
    try:
        scheme = endpoint().scheme
    except Problem as error:
        return {"error": str(error)}
    return {"application": APP, "namespace": NS, "transport": scheme,
            "allowed_keys": sorted(KEYS), "authentication": "not_checked"}


@server.tool(annotations=READ)
def apollo_targets() -> dict[str, Any]:
    """List permitted nonproduction environment/cluster pairs for agent-native."""
    try:
        return {"application": APP, "targets": [
            {"env": env, "cluster": cluster} for env, cluster in targets(endpoint())]}
    except Problem as error:
        return {"error": str(error)}


def select_values(values, keys):
    output = {}
    for key in keys:
        if key not in values:
            output[key] = {"status": "not_in_release"}
            continue
        value = str(values[key]).strip()
        if re.fullmatch(r"true|false|-?[0-9]{1,10}(?:\.[0-9]{1,8})?", value, re.I):
            output[key] = {"status": "present", "value": value}
        else:
            output[key] = {"status": "withheld"}
    return output


@server.tool(annotations=READ)
def apollo_published(env: str, cluster: str, keys: list[str]) -> dict[str, Any]:
    """Read 1-12 allowlisted keys from the latest application release, not runtime values."""
    if env not in ENVIRONMENTS or cluster not in CLUSTERS:
        return {"error": "target_not_allowed"}
    if not 1 <= len(keys) <= 12 or not set(keys) <= KEYS:
        return {"error": "keys_not_allowed"}
    try:
        origin = endpoint()
        if (env, cluster) not in targets(origin):
            raise Problem("target_not_found")
        row = get(RELEASE_PATHS[env, cluster], origin=origin)
        if not isinstance(row, dict) or not isinstance(row.get("configurations"), dict):
            raise Problem("invalid_release")
        for field, expected in (("appId", APP), ("clusterName", cluster), ("namespaceName", NS)):
            if row.get(field) != expected:
                raise Problem("release_identity_mismatch")
        return {"application": APP, "env": env, "cluster": cluster, "namespace": NS,
                "release_id": row.get("id") if type(row.get("id")) is int else None,
                "source": "latest_published", "values": select_values(row["configurations"], keys)}
    except Problem as error:
        return {"error": str(error)}


if __name__ == "__main__":
    server.run(transport="stdio")
