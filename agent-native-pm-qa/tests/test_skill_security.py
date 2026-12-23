"""Offline boundaries: synthetic Portal and mocked child processes only."""
import json
import os
import re
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import apollo_mcp as ap, pmqa_graph as graph


class SkillSecurityTest(unittest.TestCase):
    @patch.object(ap.sys, 'platform', 'darwin')
    @patch.dict(os.environ, {'APOLLO_PORTAL': 'https://portal.example.invalid:8443/',
                             'UNRELATED': 'must-not-inherit'}, clear=True)
    @patch.object(subprocess, 'run')
    def test_keychain_isolation(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, 'test-only\n')
        self.assertEqual(ap.credential(ap.endpoint()), 'test-only')
        args, options = run.call_args
        self.assertEqual(args[0], ['/usr/bin/security', 'find-generic-password', '-s',
                                   ap.SERVICE, '-a', 'https://portal.example.invalid:8443/agent-native', '-w'])
        self.assertIs(options['shell'], False)
        self.assertEqual(options['stdin'], subprocess.DEVNULL)
        self.assertEqual(options['env'], {'PATH': '/usr/bin:/bin'})
        run.side_effect = subprocess.TimeoutExpired('security', 12)
        with self.assertRaisesRegex(ap.Problem, 'credential_unavailable'):
            ap.credential(ap.endpoint())

    @patch.dict(os.environ, {'APOLLO_PORTAL': 'https://portal.example.invalid',
                             'APOLLO_OPENAPI_TOKEN': 'test-only'}, clear=True)
    @patch.object(subprocess, 'run')
    def test_environment_avoids_lookup(self, run):
        self.assertEqual(ap.credential(ap.endpoint()), 'test-only')
        run.assert_not_called()

    def test_mac_policy_required(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'HOME': tmp}, clear=True), \
             patch.object(graph.sys, 'platform', 'darwin'), patch.object(graph.shutil, 'which', return_value='/bin/node'), \
             patch.object(Path, 'exists', return_value=True), patch.object(subprocess, 'run') as run:
            js = Path(tmp) / '.local/share/agent-native-pm-qa/codegraph-1.6.7/dist/bin/codegraph.js'
            js.parent.mkdir(parents=True)
            js.touch()
            g = graph.Graph(Path(tmp))
            self.assertEqual(g.command[0], '/usr/bin/sandbox-exec')
            policy = g.command[g.command.index('-p') + 1]
            for rule in ('(deny network*)', '(deny process-exec)', '(deny file-write*)'):
                self.assertIn(rule, policy)
            self.assertNotIn('(subpath "/dev")', policy)
            with patch.object(graph, 'PROFILE_PATH', Path(tmp) / 'missing.json'):
                g = graph.Graph(Path(tmp))
                self.assertEqual(g.sync({}), 'unavailable')
                with self.assertRaises(ValueError):
                    g.run('init')
                run.assert_not_called()

    def test_grants_cannot_expand_sandbox(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = Path(tmp) / 'policy.json'
            original = graph.read(graph.PROFILE_PATH)
            with patch.object(graph, 'PROFILE_PATH', spec):
                for change in ({'LIB': ['file-write*']}, {'ROOT': ['file-read*']},
                               {'NODE': ['network*']}, {'CACHE': ['process-exec']},
                               {'NULL': [None]}, {'LIB': []}):
                    spec.write_text(json.dumps({**original, **change}))
                    self.assertIsNone(graph.sandbox_profile())

    @patch.dict(os.environ, {'APOLLO_PORTAL': 'https://portal.example.invalid'}, clear=True)
    def test_path_and_origin_checked_before_secret_or_network(self):
        origin = ap.endpoint()
        with patch.object(ap, 'credential') as secret, patch.object(ap.http.client, 'HTTPSConnection') as connect:
            for path in ('apps/another/envclusters', ap.TARGETS_PATH + '?q=value',
                         'envs/PRO/apps/agent-native/clusters/default/namespaces/application/releases/latest'):
                with self.assertRaisesRegex(ap.Problem, 'path_not_allowed'):
                    ap.get(path, origin=origin)
            os.environ['APOLLO_PORTAL'] = 'https://other.example.invalid'
            with self.assertRaisesRegex(ap.Problem, 'portal_changed'):
                ap.get(ap.TARGETS_PATH, origin=origin)
            secret.assert_not_called()
            connect.assert_not_called()

    def test_handbook_links_are_shallow_and_acyclic(self):
        root = Path(__file__).resolve().parents[1]

        def walk(page, parents):
            self.assertNotIn(page, parents)
            self.assertLessEqual(len(parents), 4, page)
            for link in re.findall(r'\]\(([^)\s]+\.md)(?:#[^)]*)?\)', page.read_text(encoding='utf-8')):
                if '://' in link:
                    continue
                child = (page.parent / link).resolve()
                self.assertIn(root, child.parents)
                self.assertTrue(child.is_file(), child)
                walk(child, parents + [page])

        walk(root / 'SKILL.md', [])
