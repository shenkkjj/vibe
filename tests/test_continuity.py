"""Synthetic continuity regressions; checkpoints never prove workflow acceptance."""
import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from test_workflow import Project, SCRIPT as WORKFLOW

SCRIPT = WORKFLOW.parent / 'continuity.py'
CHECKPOINT = '.vibe-flow/working/checkpoint.json'
INPUT = '.vibe-flow/working/checkpoint-input.json'
DRAFTS = '.vibe-flow/working/drafts/'


class ContinuityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='vibe-continuity-')
        self.addCleanup(self.tmp.cleanup)
        self.p = Project(self.tmp.name)
        self.p.write('AGENTS.md', '# Fixture rules\nRead the actual project files before resuming.\n')
        self.p.write(DRAFTS + 'current.md', '# Current draft\nKnown: a local note tool.\n')
        self.payload = {
            'stage': 'requirements',
            'step': 'clarifying-storage',
            'summary': 'Local use is decided; storage retention is still undecided.',
            'next_action': 'Wait for the storage answer, then update the current requirement draft.',
            'read_first': ['AGENTS.md', DRAFTS + 'current.md'],
            'open_questions': ['Should saved notes survive closing the program?'],
            'waiting_for': 'user',
            'decisions': ['Local use only; do not ask this again.'],
            'completed': ['User and main use case have been identified.'],
        }

    def call(self, *args, expected=0, root=None):
        result = subprocess.run([sys.executable, '-B', str(SCRIPT), '--project', str(root or self.p.root), *args],
                                capture_output=True, text=True, encoding='utf-8')
        try:
            data = json.loads(result.stdout)
        except Exception as exc:
            raise AssertionError(f'Non-JSON output {result.returncode}: {result.stdout} {result.stderr}') from exc
        self.assertEqual(result.returncode, expected, (data, result.stderr))
        self.assertNotIn('Traceback', result.stderr)
        return data

    def save(self, revision=0, expected=0, **changes):
        payload = dict(copy.deepcopy(self.payload), **changes)
        if payload.get('task_id') is None:
            payload.pop('task_id', None)
        self.p.write(INPUT, payload)
        return self.call('save', '--input', INPUT, '--expect-revision', str(revision), expected=expected)

    def discard(self, paths, revision, expected=0, reason='User rejected this proposed direction.'):
        args = ['discard']
        for path in paths:
            args += ['--path', path]
        return self.call(*args, '--reason', reason, '--expect-revision', str(revision), expected=expected)

    def checkpoint(self):
        return self.p.read(CHECKPOINT)

    def state_bytes(self):
        return (self.p.root / '.vibe-flow/state.json').read_bytes()

    def in_process(self, *args):
        spec = importlib.util.spec_from_file_location('continuity_fault_fixture', SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            try:
                result = module.main(['--project', str(self.p.root), *args])
            except SystemExit as exc:
                result = exc.code
        return result, json.loads(output.getvalue())

    def test_each_stage_saves_midstep_and_reopens_in_a_fresh_process(self):
        before = self.state_bytes()
        for revision, stage in enumerate(('requirements', 'design', 'plan', 'build', 'verify')):
            with self.subTest(stage=stage):
                saved = self.save(revision, stage=stage, **({'task_id': 'T1'} if stage == 'build' else {}))
                self.assertTrue(saved['ok'])
                self.assertTrue(saved['advisory_only'])
                self.assertEqual(saved['revision'], revision + 1)
                shown = self.call('show')
                checkpoint = shown['checkpoint']
                self.assertEqual(checkpoint['stage'], stage)
                self.assertEqual(checkpoint['step'], self.payload['step'])
                self.assertEqual(checkpoint['open_questions'], self.payload['open_questions'])
                self.assertEqual(checkpoint['waiting_for'], 'user')
                self.assertEqual(checkpoint['decisions'], self.payload['decisions'])
                self.assertEqual(checkpoint['read_first'][1], self.p.ref(DRAFTS + 'current.md'))
                self.assertFalse(shown['mismatches'])
        self.assertEqual(before, self.state_bytes())

    def test_checkpoint_and_raw_draft_are_portable_to_a_different_project_root(self):
        self.save()
        with tempfile.TemporaryDirectory(prefix='vibe-handoff-parent-') as parent:
            moved = Path(parent) / 'received-project'
            shutil.copytree(self.p.root, moved)
            shown = self.call('show', root=moved)
            self.assertEqual(shown['checkpoint'], self.checkpoint())
            self.assertFalse(shown['mismatches'])
            self.assertEqual((moved / DRAFTS / 'current.md').read_bytes(), (self.p.root / DRAFTS / 'current.md').read_bytes())
            self.assertNotIn(str(self.p.root), json.dumps(shown['checkpoint']))
            self.assertEqual(shown['checkpoint']['open_questions'], self.payload['open_questions'])
            self.assertFalse(json.loads((moved / '.vibe-flow/state.json').read_text())['task_passes'])

    def test_show_without_checkpoint_is_readonly_and_does_not_invent_a_breakpoint(self):
        before = self.state_bytes()
        shown = self.call('show', expected=2)
        self.assertIsNone(shown['checkpoint'])
        self.assertTrue(shown['advisory_only'])
        self.assertEqual(before, self.state_bytes())
        self.assertFalse((self.p.root / CHECKPOINT).exists())

    def test_changed_or_missing_read_first_is_reported_without_updating_old_hash(self):
        self.save()
        checkpoint = (self.p.root / CHECKPOINT).read_bytes()
        self.p.write(DRAFTS + 'current.md', 'A newly edited proposal that needs inspection.')
        changed = self.call('show', expected=2)
        self.assertTrue(changed['mismatches'])
        self.assertTrue(changed['inspection_required'])
        self.assertIn('current.md', json.dumps(changed['mismatches']))
        (self.p.root / DRAFTS / 'current.md').unlink()
        missing = self.call('show', expected=2)
        self.assertTrue(missing['mismatches'])
        self.assertEqual(checkpoint, (self.p.root / CHECKPOINT).read_bytes())

    def test_missing_save_input_reference_fails_without_clobbering_checkpoint(self):
        self.save()
        before = (self.p.root / CHECKPOINT).read_bytes()
        self.save(1, expected=3, read_first=['missing-current-draft.md'])
        self.assertEqual(before, (self.p.root / CHECKPOINT).read_bytes())

    def test_interrupted_checkpoint_write_keeps_previous_checkpoint_and_cleans_its_temp_file(self):
        self.save()
        before = (self.p.root / CHECKPOINT).read_bytes()
        self.p.write(INPUT, dict(self.payload, step='second-agent-resume'))
        spec = importlib.util.spec_from_file_location('continuity_atomic_fixture', SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        output = io.StringIO()
        with mock.patch.object(module.os, 'replace', side_effect=OSError('synthetic atomic write interruption')):
            with contextlib.redirect_stdout(output):
                code = module.main(['--project', str(self.p.root), 'save', '--input', INPUT, '--expect-revision', '1'])
        result = json.loads(output.getvalue())
        self.assertEqual(code, 3)
        self.assertEqual(result['error'], 'invalid_checkpoint_or_protocol')
        self.assertEqual(before, (self.p.root / CHECKPOINT).read_bytes())
        self.assertFalse((self.p.root / '.vibe-flow/state.lock').exists())
        self.assertEqual(list((self.p.root / '.vibe-flow/working').glob('.checkpoint-*.tmp')), [])
    def test_stale_checkpoint_revision_and_existing_lock_preserve_all_state(self):
        self.save()
        checkpoint, state = (self.p.root / CHECKPOINT).read_bytes(), self.state_bytes()
        self.save(0, expected=4, step='stale-writer')
        self.p.write('.vibe-flow/state.lock', 'Existing workflow writer; ownership not inspected.')
        self.save(1, expected=2, step='lock-must-stay')
        self.assertEqual(checkpoint, (self.p.root / CHECKPOINT).read_bytes())
        self.assertEqual(state, self.state_bytes())
        self.assertEqual((self.p.root / '.vibe-flow/state.lock').read_text(), 'Existing workflow writer; ownership not inspected.')

    def test_unknown_metadata_and_duplicate_read_first_are_rejected(self):
        for extra in ({'revision': 88}, {'passed': True}, {'read_first': ['AGENTS.md', 'AGENTS.md']}):
            with self.subTest(extra=extra):
                payload = dict(self.payload, **extra)
                self.p.write(INPUT, payload)
                self.call('save', '--input', INPUT, '--expect-revision', '0', expected=3)
                self.assertFalse((self.p.root / CHECKPOINT).exists())

    def test_checkpoint_cannot_turn_an_unconfirmed_or_incomplete_project_into_pass(self):
        self.save(stage='verify', step='all-done', summary='An unreliable progress summary says complete.',
                  next_action='Deliver.', waiting_for='none', open_questions=[])
        _, status = self.p.call('status', expected=2)
        self.assertEqual(status['next_skill'], 'vibe-interview')
        self.p.call('advance', '--delivery', '--expect-revision', '0', expected=2)
        self.assertFalse(self.p.read('.vibe-flow/state.json')['task_passes'])
        self.assertIsNone(self.p.read('.vibe-flow/state.json')['delivery'])

    def test_active_operation_is_exposed_and_never_automatically_retried_or_finished(self):
        manifest = '.vibe-flow/registrations/start-external-operation.json'
        self.p.write(manifest, {'id': 'external-op', 'operations': {'start': [
            {'id': 'purchase-1', 'description': 'Synthetic external effect; inspect durable result before any retry.'}]}})
        self.p.call('register', '--manifest', manifest, '--expect-revision', '0', expected=0)
        self.save(stage='build', waiting_for='resource')
        before = self.state_bytes()
        self.p.write('.vibe-flow/working/external-result.txt', 'Synthetic effect completed before controller interruption.')
        shown = self.call('show', expected=2)
        self.assertTrue(shown['inspection_required'])
        self.assertEqual(shown['active_operations'][0]['id'], 'purchase-1')
        self.assertEqual(before, self.state_bytes())
        self.assertEqual(len(self.p.read('.vibe-flow/state.json')['active_operations']), 1)

    def test_rejected_draft_is_physically_deleted_without_removing_selected_draft(self):
        rejected = DRAFTS + 'rejected.md'
        self.p.write(rejected, 'Rejected full proposal; this text should not be retained in checkpoint.')
        self.save(stage='design', read_first=['AGENTS.md', rejected, DRAFTS + 'current.md'])
        before = self.state_bytes()
        self.discard([rejected], 1)
        checkpoint = self.checkpoint()
        self.assertFalse((self.p.root / rejected).exists())
        self.assertTrue((self.p.root / DRAFTS / 'current.md').exists())
        self.assertNotIn(rejected, [ref['path'] for ref in checkpoint['read_first']])
        self.assertIsNone(checkpoint['pending_cleanup'])
        self.assertNotIn('Rejected full proposal', json.dumps(checkpoint))
        self.assertEqual(before, self.state_bytes())
        self.call('show')

    def test_discard_rejects_outside_drafts_root_traversal_directory_and_checkpoint(self):
        self.save()
        before = (self.p.root / CHECKPOINT).read_bytes()
        for path in ('app.py', 'AGENTS.md', '../neighbor.txt', DRAFTS, CHECKPOINT, str(self.p.root / 'app.py')):
            with self.subTest(path=path):
                self.discard([path], 1, expected=3)
                self.assertEqual(before, (self.p.root / CHECKPOINT).read_bytes())
                self.assertTrue((self.p.root / 'app.py').exists())

    def test_interrupted_cleanup_persists_pending_work_and_exact_retry_finishes(self):
        first = DRAFTS + 'rejected-one.md'
        second = DRAFTS + 'rejected-two.md'
        self.p.write(first, 'First rejected direction.')
        self.p.write(second, 'Second rejected direction.')
        self.save(stage='design', read_first=['AGENTS.md', first, second, DRAFTS + 'current.md'])
        target = (self.p.root / second).resolve()
        original_unlink = Path.unlink
        failed = False

        def fail_once(path, *args, **kwargs):
            nonlocal failed
            if path.resolve() == target and not failed:
                failed = True
                raise OSError('synthetic interrupted cleanup')
            return original_unlink(path, *args, **kwargs)

        with mock.patch.object(Path, 'unlink', fail_once):
            code, result = self.in_process('discard', '--path', first, '--path', second,
                                           '--reason', 'User rejected these directions.', '--expect-revision', '1')
        self.assertEqual(code, 2)
        self.assertEqual(result['error'], 'cleanup_pending')
        self.assertEqual(self.checkpoint()['revision'], 2)
        self.assertIsNotNone(self.checkpoint()['pending_cleanup'])
        self.assertFalse(any(row.startswith('discarded ') for row in self.checkpoint()['decisions']))
        self.assertFalse((self.p.root / first).exists())
        self.assertTrue((self.p.root / second).exists())
        resumed = self.discard([first, second], 2, reason='User rejected these directions.')
        self.assertTrue(resumed['ok'])
        self.assertEqual(resumed['revision'], 3)
        self.assertFalse((self.p.root / second).exists())
        self.assertIsNone(self.checkpoint()['pending_cleanup'])
        self.assertEqual(sum(row.startswith('discarded ') for row in self.checkpoint()['decisions']), 2)
    def test_discard_refuses_draft_edited_since_the_checkpoint(self):
        self.save()
        self.p.write(DRAFTS + 'current.md', 'Concurrent user edit must survive.')
        self.discard([DRAFTS + 'current.md'], 1, expected=2)
        self.assertEqual((self.p.root / DRAFTS / 'current.md').read_text(), 'Concurrent user edit must survive.')
        self.assertEqual(self.checkpoint()['revision'], 1)

    def test_hardlinked_rejected_draft_is_not_deleted(self):
        linked = self.p.root / DRAFTS / 'hardlink.md'
        os.link(self.p.root / 'app.py', linked)
        self.save()
        self.discard([DRAFTS + 'hardlink.md'], 1, expected=3)
        self.assertTrue(linked.exists())
        self.assertTrue((self.p.root / 'app.py').exists())

    def test_symlinked_draft_is_not_followed_or_deleted(self):
        linked = self.p.root / DRAFTS / 'alias.md'
        try:
            linked.symlink_to(self.p.root / 'app.py')
        except OSError as exc:
            self.skipTest('Symlink creation unavailable on this host: ' + str(exc))
        self.save()
        self.discard([DRAFTS + 'alias.md'], 1, expected=3)
        self.assertTrue(linked.is_symlink())
        self.assertTrue((self.p.root / 'app.py').exists())

    def test_legacy_registered_draft_reference_blocks_cleanup_instead_of_hiding_history(self):
        draft = DRAFTS + 'legacy-selected.md'
        document = self.p.write(draft, 'Legacy registered selection must not be removed by draft cleanup.')
        contract = self.p.write('.vibe-flow/contracts/legacy-requirements.json', {
            'document': document, 'acceptance': [{'id': 'A1', 'required': True}], 'hosts': [{'id': 'local'}]})
        self.p.state['contracts']['requirements'] = contract
        self.p.save()
        self.save()
        before = self.state_bytes()
        self.discard([draft], 1, expected=3)
        self.assertTrue((self.p.root / draft).exists())
        self.assertEqual(before, self.state_bytes())

    def test_working_hardlink_alias_cannot_disguise_source_as_a_persistent_ref(self):
        alias = DRAFTS + 'source-alias.md'
        os.link(self.p.root / 'app.py', self.p.root / alias)
        document = self.p.ref(alias)
        contract = self.p.write('.vibe-flow/contracts/unsafe-alias.json', {
            'document': document, 'acceptance': [{'id': 'A1', 'required': True}], 'hosts': [{'id': 'local'}]})
        manifest = '.vibe-flow/registrations/unsafe-alias.json'
        self.p.write(manifest, {'id': 'unsafe-alias', 'contracts': {'requirements': contract['path']}})
        self.p.call('register', '--manifest', manifest, '--expect-revision', '0', expected=3)
        self.assertTrue((self.p.root / alias).exists())
        self.assertTrue((self.p.root / 'app.py').exists())

    def test_working_files_cannot_be_registered_as_immutable_contract_inputs(self):
        document = self.p.ref(DRAFTS + 'current.md')
        contract = self.p.write('.vibe-flow/contracts/unsafe-requirements.json', {
            'document': document, 'acceptance': [{'id': 'A1', 'required': True}], 'hosts': [{'id': 'local'}]})
        manifest = '.vibe-flow/registrations/unsafe-working-ref.json'
        self.p.write(manifest, {'id': 'unsafe-working-ref', 'contracts': {'requirements': contract['path']}})
        before = self.state_bytes()
        self.p.call('register', '--manifest', manifest, '--expect-revision', '0', expected=3)
        self.assertEqual(before, self.state_bytes())


if __name__ == '__main__':
    unittest.main()









