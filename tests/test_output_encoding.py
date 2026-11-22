"""Console-encoding regressions: every CLI prints UTF-8 JSON whatever the console code page is."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from test_workflow import Project, SCRIPT as WORKFLOW

SCRIPTS = WORKFLOW.parent
CHECKPOINT_INPUT = '.vibe-flow/working/checkpoint-input.json'
# U+2705 has no GBK encoding: a default Chinese Windows console cannot print it.
TEXT = '需求确认 ✅ 下一步'
# Stand-in for any console that cannot encode TEXT, reproducible on every platform.
NARROW = {key: value for key, value in os.environ.items() if key != 'PYTHONUTF8'}
NARROW['PYTHONIOENCODING'] = 'ascii'


class OutputEncodingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='vibe-encoding-')
        self.addCleanup(self.tmp.cleanup)
        self.p = Project(self.tmp.name)

    def call(self, script, *args, expected):
        result = subprocess.run([sys.executable, '-B', str(SCRIPTS / script), '--project', str(self.p.root), *args],
                                capture_output=True, env=NARROW)
        stderr = result.stderr.decode('utf-8', 'replace')
        self.assertNotIn('Traceback', stderr)
        self.assertEqual(result.returncode, expected, (result.stdout, stderr))
        return json.loads(result.stdout.decode('utf-8'))

    def save_checkpoint(self):
        self.p.write('AGENTS.md', '# Fixture rules\n')
        self.p.write(CHECKPOINT_INPUT, {
            'stage': 'requirements', 'step': 'encoding-check', 'summary': TEXT, 'next_action': TEXT,
            'read_first': ['AGENTS.md'], 'open_questions': [], 'waiting_for': 'none'})
        return self.call('continuity.py', 'save', '--input', CHECKPOINT_INPUT, '--expect-revision', '0', expected=0)

    def test_workflow_reports_a_non_ascii_path_instead_of_crashing(self):
        self.p.write('manifest.json', {'id': 'M1', 'contracts': {'requirements': f'docs/{TEXT}.json'}})
        out = self.call('workflow.py', 'register', '--manifest', 'manifest.json', '--expect-revision', '0', expected=3)
        self.assertEqual(out['error'], 'invalid_protocol')
        self.assertIn(TEXT, out['message'])

    def test_continuity_round_trips_non_ascii_checkpoint_text(self):
        self.save_checkpoint()
        shown = self.call('continuity.py', 'show', expected=0)
        self.assertEqual(shown['checkpoint']['summary'], TEXT)
        self.assertEqual(shown['checkpoint']['next_action'], TEXT)

    def test_harness_status_carries_non_ascii_checkpoint_text(self):
        self.save_checkpoint()
        out = self.call('harness.py', 'status', expected=2)
        self.assertEqual(out['continuity']['checkpoint']['summary'], TEXT)

    def test_task_packet_reports_a_non_ascii_packet_name(self):
        out = self.call('task_packet.py', 'validate', '--packet', f'.vibe-flow/handoffs/{TEXT}.json', expected=2)
        self.assertEqual(out['error'], 'not_ready')
        self.assertIn(TEXT, out['missing'][0])

    def test_every_cli_defaults_project_to_current_directory(self):
        self.save_checkpoint()
        cases = (
            ('workflow.py', ('status',), 2),
            ('continuity.py', ('show',), 0),
            ('harness.py', ('status',), 2),
            ('task_packet.py', ('validate', '--packet', f'.vibe-flow/handoffs/{TEXT}.json'), 2),
        )
        for script, args, expected in cases:
            result = subprocess.run([sys.executable, '-B', str(SCRIPTS / script), *args],
                                    cwd=self.p.root, capture_output=True, env=NARROW)
            self.assertEqual(result.returncode, expected, (script, result.stderr))
            self.assertIsInstance(json.loads(result.stdout.decode('utf-8')), dict, script)


if __name__ == '__main__':
    unittest.main()
