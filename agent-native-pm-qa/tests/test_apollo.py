"""Offline tests. No Portal, Keychain or real token required."""
import http.client
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from scripts import apollo_mcp as ap

KEY = "agent.create-plan-route.enabled"
ENV = [{"env": "DEV", "clusters": ["local", "test", "prod", "../test"]},
       {"env": "PRO", "clusters": ["local"]}]
RELEASE = {"appId": "agent-native", "namespaceName": "application",
           "clusterName": "local", "id": 42,
           "configurations": {KEY: "false", "private": "never-return"}}


@patch.dict(os.environ, {"APOLLO_PORTAL": "https://portal.example.invalid"}, clear=True)
class ApolloTest(unittest.TestCase):
    def test_targets(self):
        with patch.object(ap, "get", return_value=ENV) as get:
            self.assertEqual(ap.targets(ap.endpoint()), [("DEV", "local"), ("DEV", "test")])
            get.assert_called_once_with("apps/agent-native/envclusters", origin=ap.endpoint())

    def test_input_rejected_before_network(self):
        with patch.object(ap, "get") as get:
            for args in [("PRO", "local", [KEY]), ("DEV", "prod", [KEY]),
                         ("DEV", "../local", [KEY]), ("DEV", "local", []),
                         ("DEV", "local", [KEY] * 13),
                         ("DEV", "local", [KEY, "agent.ai.intent-self-hosted.api-key"])]:
                self.assertIn("error", ap.apollo_published(*args))
            get.assert_not_called()

    def test_missing_withheld_and_false(self):
        absent = "agent.create-plan-route.threshold"
        hidden = "adaptive.review.enable"
        row = {**RELEASE, "configurations": {**RELEASE["configurations"], hidden: "never-return"}}
        with patch.object(ap, "get", side_effect=[ENV, row]) as get:
            data = ap.apollo_published("DEV", "local", [KEY, absent, hidden])
            get.assert_called_with("envs/DEV/apps/agent-native/clusters/local/namespaces/application/releases/latest", origin=ap.endpoint())
            self.assertNotIn("never-return", str(data))
            self.assertEqual(data["values"][KEY]["value"], "false")
            self.assertEqual(data["values"][absent]["status"], "not_in_release")
            self.assertEqual(data["values"][hidden]["status"], "withheld")

    def test_identity_mismatch_or_missing(self):
        for row in [{**RELEASE, "clusterName": "default"}, {**RELEASE, "appId": "other"},
                    {**RELEASE, "namespaceName": "other"}, {}]:
            with patch.object(ap, "get", side_effect=[ENV, row]):
                self.assertIn("error", ap.apollo_published("DEV", "local", [KEY]))
        with patch.object(ap, "get", return_value=[]):
            self.assertEqual(ap.apollo_published("DEV", "local", [KEY]), {"error": "target_not_found"})

    def test_origin(self):
        for url in ("https://me@example.org", "https://a/path", "https://a?x", "http://10.0.0.1"):
            with patch.dict(os.environ, {"APOLLO_PORTAL": url}, clear=True):
                self.assertIn("error", ap.apollo_status())
        for url, valid in [("http://192.168.1.1:8070", True), ("http://8.8.8.8", False)]:
            with patch.dict(os.environ, {"APOLLO_PORTAL": url, "APOLLO_ALLOW_HTTP_ORIGIN": url}):
                self.assertEqual("error" not in ap.apollo_status(), valid)

    def test_no_redirect_or_raw_error(self):
        with patch.dict(os.environ, {"APOLLO_PORTAL": "https://portal.example.invalid",
                                     "APOLLO_OPENAPI_TOKEN": "fake-test-only"}), \
             patch.object(http.client, "HTTPSConnection") as client:
            conn = client.return_value
            response = conn.getresponse.return_value
            for status in [302, 401, 403, 404, 500]:
                response.status = status
                self.assertEqual(ap.apollo_targets(), {"error": f"http_{status}"})
            self.assertEqual(conn.request.call_count, 5)
            self.assertEqual(conn.request.call_args.args[0], "GET")
            response.read.assert_not_called()
            response.status = 200
            response.read.return_value = b"not JSON - private"
            self.assertEqual(ap.apollo_targets(), {"error": "invalid_response"})
            response.read.return_value = b"_" * (ap.LIMIT + 1)
            self.assertEqual(ap.apollo_targets(), {"error": "response_too_large"})


class ProtocolTest(unittest.IsolatedAsyncioTestCase):
    async def test_real_stdio(self):
        script = Path(ap.__file__).resolve()
        spec = StdioServerParameters(command=sys.executable, args=["-I", "-B", str(script)],
                                     env={"APOLLO_PORTAL": "https://portal.example.invalid"})
        async with stdio_client(spec) as (reader, writer):
            async with ClientSession(reader, writer) as client:
                await client.initialize()
                tools = (await client.list_tools()).tools
                self.assertEqual({t.name for t in tools},
                                 {"apollo_status", "apollo_targets", "apollo_published"})
                self.assertTrue(all(t.annotations.readOnlyHint for t in tools))
                response = await client.call_tool("apollo_status", {})
                self.assertIn(KEY, response.structuredContent["allowed_keys"])
                blocked = await client.call_tool("apollo_published",
                    {"env": "PRO", "cluster": "prod", "keys": [KEY]})
                self.assertEqual(blocked.structuredContent, {"error": "target_not_allowed"})
