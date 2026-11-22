"""Synthetic adapter tests; fixtures are not product approvals or acceptance."""
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from test_workflow import Project, SCRIPT as WORKFLOW

SCRIPT = WORKFLOW.parent / 'harness.py'
CONTINUITY = WORKFLOW.parent / 'continuity.py'
CHECKPOINT = '.vibe-flow/working/checkpoint.json'
DOCS = ['docs/PRD.md', 'docs/DESIGN.md', 'docs/PLAN.md', 'docs/STATUS.md', 'AGENTS.md', 'README.md']


class HarnessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='vibe-harness-')
        self.addCleanup(self.tmp.cleanup)
        self.p = Project(self.tmp.name)
        for name in DOCS:
            self.p.write(name, '# Synthetic document\nGuard fixture only.\n')

    def call(self, *args, expected=None, root=None):
        run = subprocess.run([sys.executable, '-B', str(SCRIPT), '--project', str(root or self.p.root), *args],
                             capture_output=True, text=True, encoding='utf-8')
        result = json.loads(run.stdout)
        if expected is not None:
            self.assertEqual(run.returncode, expected, (result, run.stderr))
        return run.returncode, result

    def save_checkpoint(self, read_first=None, stage='build'):
        current = self.p.read(CHECKPOINT)['revision'] if (self.p.root / CHECKPOINT).exists() else 0
        relative = '.vibe-flow/working/input.json'
        self.p.write(relative, {'stage': stage, 'step': 'synthetic-check', 'summary': 'Fixture only.',
                               'next_action': 'Check current fixture.', 'read_first': DOCS if read_first is None else read_first,
                               'open_questions': [], 'waiting_for': 'none'})
        run = subprocess.run([sys.executable, '-B', str(CONTINUITY), '--project', str(self.p.root),
                              'save', '--input', relative, '--expect-revision', str(current)],
                             capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return json.loads(run.stdout)

    def task_ready(self):
        self.p.setup()
        ev = self.p.evidence()
        self.p.review([ev])
        return ev

    def files(self):
        return {str(p.relative_to(self.p.root)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.p.root.rglob('*') if p.is_file()}

    def module(self):
        spec = importlib.util.spec_from_file_location('harness_test_module', SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_uninitialized_status_does_not_invent_completion_or_write(self):
        with tempfile.TemporaryDirectory(prefix='vibe-new-harness-') as fresh:
            _, out = self.call('status', expected=2, root=fresh)
            self.assertFalse(out['ok'])
            self.assertEqual(out['next_skill'], 'grill')
            self.assertEqual(out['workflow']['next_skill'], 'vibe-interview')
            self.assertFalse(list(Path(fresh).iterdir()))

    def test_status_is_readonly_and_maps_raw_kernel_status(self):
        self.p.setup()
        self.save_checkpoint()
        before = self.files()
        _, out = self.call('status', expected=2)
        self.assertEqual(out['next_skill'], 'build')
        self.assertEqual(out['workflow']['next_skill'], 'vibe-build')
        self.assertEqual(self.files(), before)
        self.assertEqual(out['continuity']['checkpoint']['stage'], 'build')

    def test_missing_checkpoint_blocks_valid_kernel_task(self):
        self.task_ready()
        self.p.call('check', '--task', 'T1', expected=0)
        _, out = self.call('check', '--task', 'T1', expected=2)
        self.assertEqual(out['error'], 'continuity_not_ready')
        self.assertEqual(out['next_skill'], 'build')
        self.assertFalse(self.p.read('.vibe-flow/state.json')['task_passes'])

    def test_incomplete_read_first_cannot_gate_even_if_show_ok(self):
        self.task_ready()
        self.save_checkpoint(read_first=DOCS[:-1])
        _, out = self.call('check', '--task', 'T1', expected=2)
        self.assertTrue(out['continuity']['ok'])
        self.assertIn('README.md', str(out['missing']))
        self.save_checkpoint()
        self.call('check', '--task', 'T1', expected=0)

    def test_docs_drift_blocks_otherwise_valid_current_candidate(self):
        self.p.setup()
        self.save_checkpoint()
        self.p.write('docs/STATUS.md', '# Updated current work\nNot yet checkpointed.\n')
        ev = self.p.evidence()
        self.p.review([ev])
        self.p.call('check', '--task', 'T1', expected=0)
        _, out = self.call('advance', '--task', 'T1', '--expect-revision', '0', expected=2)
        self.assertEqual(out['continuity']['mismatches'][0]['path'], 'docs/STATUS.md')
        self.assertFalse(self.p.read('.vibe-flow/state.json')['task_passes'])
        self.save_checkpoint()
        self.call('advance', '--task', 'T1', '--expect-revision', '0', expected=0)
        self.assertEqual(len(self.p.read('.vibe-flow/state.json')['task_passes']), 1)

    def test_complete_docs_do_not_replace_independent_review(self):
        self.p.setup()
        self.p.evidence()
        self.save_checkpoint()
        _, out = self.call('advance', '--task', 'T1', '--expect-revision', '0', expected=2)
        self.assertEqual(out['next_skill'], 'review')
        self.assertEqual(out['workflow']['next_skill'], 'vibe-review')
        self.assertFalse(self.p.read('.vibe-flow/state.json')['task_passes'])

    def test_advance_retains_kernel_blocker_gate(self):
        self.p.setup()
        ev = self.p.evidence()
        finding = {'id': 'F1', 'severity': 'blocker', 'requirement': 'A1',
                   'evidence': [self.p.artifact('finding')], 'impact': 'Fixture fails',
                   'fix': 'Repair fixture', 'retest': 'Run fixture', 'route': 'build'}
        self.p.review([ev], verdict='fail', findings=[finding])
        self.save_checkpoint()
        self.call('advance', '--task', 'T1', '--expect-revision', '0', expected=2)
        self.assertFalse(self.p.read('.vibe-flow/state.json')['task_passes'])

    def test_advance_retains_kernel_dependency_gate(self):
        self.p.setup()
        plan = self.p.read(self.p.state['contracts']['plan']['path'])
        plan['tasks'].append({'id': 'T2', 'document': self.p.write('.vibe-flow/tasks/T2.md', '# T2 fixture'),
                              'depends_on': ['T1'], 'acceptance': ['A1'], 'outcome': 'Second fixture', 'run': 'python app.py'})
        self.p.state['contracts']['plan'] = self.p.write('.vibe-flow/plan-v2.json', plan)
        self.p.save()
        self.save_checkpoint()
        _, out = self.call('advance', '--task', 'T2', '--expect-revision', '0', expected=2)
        self.assertIn('dependency', str(out['missing']))
        self.assertFalse(self.p.read('.vibe-flow/state.json')['task_passes'])

    def test_delivery_retains_required_host_gate_and_full_review_route(self):
        self.p.setup(hosts=['windows', 'linux'])
        self.p.finish_task()
        ev = [self.p.evidence('final_check'), self.p.evidence('host_run', 'windows')]
        self.p.review(ev, scope='delivery')
        self.save_checkpoint(stage='verify')
        _, out = self.call('status', expected=2)
        self.assertEqual((out['next_skill'], out['scope']), ('review', 'full'))
        self.assertEqual(out['workflow']['next_skill'], 'vibe-verify')
        _, out = self.call('advance', '--delivery', '--expect-revision', '1', expected=2)
        self.assertIn('linux', str(out['missing']))
        self.assertIsNone(self.p.read('.vibe-flow/state.json')['delivery'])

    def test_complete_status_never_automatically_routes_release(self):
        self.p.setup()
        self.p.finish_task()
        self.p.finish_delivery()
        self.save_checkpoint(stage='verify')
        _, out = self.call('status', expected=0)
        self.assertTrue(out['ok'])
        self.assertIsNone(out.get('next_skill'))
        self.assertIsNone(out['workflow']['next_skill'])

    def test_locked_advance_rechecks_checkpoint_and_preserves_state(self):
        self.task_ready()
        self.save_checkpoint()
        module = self.module()
        original = module.workflow.Project.write_atomic
        before = (self.p.root / '.vibe-flow/state.json').read_bytes()
        def changed_before_lock(project, value, expected_raw, verify=None):
            cp = self.p.read(CHECKPOINT)
            cp['summary'] = 'Concurrent writer changed this checkpoint.'
            self.p.write(CHECKPOINT, cp)
            return original(project, value, expected_raw, verify)
        with mock.patch.object(module.workflow.Project, 'write_atomic', changed_before_lock):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = module.main(['--project', str(self.p.root), 'advance', '--task', 'T1', '--expect-revision', '0'])
        out = json.loads(output.getvalue())
        self.assertEqual(code, 4, out)
        self.assertIn('continuity', out['message'])
        self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())
        self.assertFalse((self.p.root / '.vibe-flow/state.lock').exists())

    def test_route_mapping_retains_six_skill_names(self):
        module = self.module()
        for raw, expected in [('vibe-interview', 'grill'), ('vibe-design', 'design'), ('vibe-plan', 'plan'),
                              ('vibe-build', 'build'), ('vibe-review', 'review'), ('vibe-verify', 'review')]:
            self.assertEqual(module._mapped(raw)['skill'], expected)
        self.assertEqual(module._mapped('vibe-verify')['scope'], 'full')


if __name__ == '__main__':
    unittest.main()
