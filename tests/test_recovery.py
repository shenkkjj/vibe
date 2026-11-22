"""Synthetic fault/recovery tests; none of these records are product acceptance."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from test_workflow import Project, SCRIPT

spec = importlib.util.spec_from_file_location('vibe_workflow_guard', SCRIPT)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='vibe-recovery-')
        self.addCleanup(self.tmp.cleanup)
        self.p = Project(self.tmp.name).setup()
        self.tx = 0

    def register(self, manifest, revision=None, expected=0):
        self.tx += 1
        manifest = dict(id=f'tx-{self.tx}', **manifest)
        path = f'.vibe-flow/transactions/{manifest["id"]}.json'
        self.p.write(path, manifest)
        result = self.p.call('register', '--manifest', path, '--expect-revision', str(self.p.state['revision'] if revision is None else revision), expected=expected)
        self.p.state = self.p.read('.vibe-flow/state.json')
        return path, result[1]

    def detached_review(self, evidence, **overrides):
        ref = self.p.review(evidence, **overrides)
        self.p.state['reviews'].pop()
        self.p.save()
        return ref

    def attempt(self, ev=None, **overrides):
        ev = ev or self.p.evidence()
        raw = self.detached_review([ev], timestamp=None, completed=False, verdict='blocked', **overrides)
        self.register({'review_attempts': [{'id': 'attempt-1', 'path': raw['path'], 'scope': 'task', 'task_id': 'T1', 'reason': 'Original reviewer lacked a clock.'}]})
        return ev, raw

    def recovery_report(self, ev, raw, **overrides):
        fields = {'attempt_resolutions': [{'attempt_id': 'attempt-1', 'reason': 'Read original blocked report and repeated its missing checks.', 'evidence': [self.p.artifact('raw-recheck')]}]}
        fields.update(overrides)
        return self.detached_review([ev, raw], **fields)

    def test_invalid_raw_retained_snapshot_available_and_recovery_can_pass(self):
        ev, raw = self.attempt()
        before = (self.p.root / raw['path']).read_bytes()
        _, snap = self.p.call('snapshot', expected=0)
        self.assertFalse(snap['gate_eligible'])
        self.assertEqual(snap['pending_attempts'], ['attempt-1'])
        _, status = self.p.call('status', expected=2)
        self.assertEqual(status['next_skill'], 'vibe-review')
        self.p.call('check', '--task', 'T1', expected=2)
        recovered = self.recovery_report(ev, raw)
        self.register({'reviews': [recovered['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(recovered['path'])['id']}]})
        self.assertEqual(before, (self.p.root / raw['path']).read_bytes())
        self.p.call('check', '--task', 'T1', expected=0)
        self.p.advance()
        self.assertEqual(len(self.p.state['review_attempts']), 1)
        self.assertEqual(len(self.p.state['attempt_dispositions']), 1)

    def test_unregistered_raw_diagnostics_do_not_prevent_snapshot(self):
        ev = self.p.evidence()
        self.detached_review([ev], timestamp=None)
        before = (self.p.root / '.vibe-flow/state.json').read_bytes()
        _, snap = self.p.call('snapshot', expected=0)
        self.assertFalse(snap['gate_eligible'])
        self.assertIn('unregistered', str(snap['diagnostics']))
        self.p.call('diagnose', expected=2)
        self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())

    def test_valid_fail_or_blocked_report_cannot_be_classified_as_attempt(self):
        ev = self.p.evidence()
        for verdict in ('fail', 'blocked'):
            raw = self.detached_review([ev], verdict=verdict, completed=False)
            self.register({'review_attempts': [{'id': 'bad-' + verdict, 'path': raw['path'], 'scope': 'task', 'task_id': 'T1', 'reason': 'Do not bypass valid outcomes.'}]}, expected=3)
        self.assertFalse(self.p.state.get('review_attempts'))

    def test_registered_review_corruption_cannot_become_attempt(self):
        ev = self.p.evidence()
        raw = self.p.review([ev])
        value = self.p.read(raw['path'])
        value['timestamp'] = None
        self.p.write(raw['path'], value)
        self.register({'review_attempts': [{'id': 'attempt-1', 'path': raw['path'], 'scope': 'task', 'task_id': 'T1', 'reason': 'Tampered old report.'}]}, expected=3)
        _, snap = self.p.call('snapshot', expected=0)
        self.assertFalse(snap['gate_eligible'])
        self.assertIn('SHA-256 mismatch', str(snap['diagnostics']))

    def test_raw_attempt_invalidates_preexisting_delivery_and_history(self):
        self.p.finish_task()
        self.p.finish_delivery()
        self.attempt(self.p.state['evidence'][0])
        _, status = self.p.call('status', expected=2)
        self.assertFalse(status['ok'])
        self.p.call('check', '--delivery', expected=2)
        _, impact = self.p.call('impact', expected=0)
        self.assertFalse(impact['delivery']['current_pass_valid'])
        self.assertFalse(impact['tasks'][0]['historical_pass_valid'])

    def test_disposition_requires_raw_input_explicit_claim_and_fresh_session(self):
        ev, raw = self.attempt()
        orig = self.p.read(raw['path'])
        cases = [dict(inputs=[*self.p.state['contracts'].values(), ev]), dict(attempt_resolutions=[]), dict(session_id=orig['session_id'])]
        for index, changes in enumerate(cases):
            ref = self.recovery_report(ev, raw, **changes)
            self.register({'reviews': [ref['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(ref['path'])['id']}]}, expected=3)
        self.assertFalse(self.p.state.get('attempt_dispositions'))

    def test_new_failed_evidence_cannot_be_hidden_by_attempt_disposition(self):
        ev, raw = self.attempt()
        newer = self.p.evidence()
        data = self.p.read(newer['path'])
        data['acceptance'][0]['result'] = 'fail'
        self.p.state['evidence'][-1] = self.p.write(newer['path'], data)
        self.p.save()
        report = self.recovery_report(ev, raw)
        self.register({'reviews': [report['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(report['path'])['id']}]}, expected=2)
        self.p.call('check', '--task', 'T1', expected=2)

    def test_new_failure_reopens_previously_disposed_attempt(self):
        ev, raw = self.attempt()
        report = self.recovery_report(ev, raw)
        self.register({'reviews': [report['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(report['path'])['id']}]})
        self.p.call('check', '--task', 'T1', expected=0)
        newer = self.p.evidence()
        data = self.p.read(newer['path'])
        data['acceptance'][0]['result'] = 'fail'
        self.p.state['evidence'][-1] = self.p.write(newer['path'], data)
        self.p.save()
        _, result = self.p.call('snapshot', expected=0)
        self.assertEqual(result['pending_attempts'], ['attempt-1'])
        self.p.call('check', '--task', 'T1', expected=2)

    def test_attempt_cannot_clear_existing_blocker(self):
        ev = self.p.evidence()
        finding = {'id': 'F1', 'severity': 'blocker', 'requirement': 'A1', 'evidence': [self.p.artifact('problem')], 'impact': 'Broken result', 'fix': 'Repair', 'retest': 'Run fixture', 'route': 'build'}
        self.p.review([ev], verdict='fail', findings=[finding])
        ev, raw = self.attempt(ev)
        report = self.recovery_report(ev, raw)
        self.register({'reviews': [report['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(report['path'])['id']}]}, expected=3)
        self.p.call('check', '--task', 'T1', expected=2)

    def test_attempt_unknown_scope_cannot_be_narrowed(self):
        raw = self.p.write('.vibe-flow/reviews/truncated.json', '{truncated')
        self.register({'review_attempts': [{'id': 'truncated', 'path': raw['path'], 'scope': 'task', 'task_id': 'T1', 'reason': 'Unknown scope'}]}, expected=3)
        self.register({'review_attempts': [{'id': 'truncated', 'path': raw['path'], 'scope': 'delivery', 'reason': 'Unknown scope requires full review'}]})
        self.p.call('check', '--task', 'T1', expected=2)

    def test_register_idempotent_retry_and_content_conflict(self):
        path, out = self.register({'operations': {'start': [{'id': 'op-1', 'description': 'Inspect installation'}]}})
        before = (self.p.root / '.vibe-flow/state.json').read_bytes()
        _, retry = self.p.call('register', '--manifest', path, '--expect-revision', '999', expected=0)
        self.assertTrue(retry['idempotent'])
        self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())
        other = '.vibe-flow/transactions/different.json'
        self.p.write(other, {'id': 'tx-1', 'operations': {'start': [{'id': 'op-2', 'description': 'Different payload'}]}})
        self.p.call('register', '--manifest', other, '--expect-revision', str(out['revision']), expected=3)
        self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())

    def test_idempotent_retry_rechecks_original_file_hash(self):
        ev = self.p.evidence()
        self.p.state['evidence'].pop()
        self.p.save()
        path, _ = self.register({'evidence': [ev['path']]})
        data = self.p.read(ev['path'])
        data['acceptance'][0]['actual'] = 'tampered'
        self.p.write(ev['path'], data)
        self.p.call('register', '--manifest', path, '--expect-revision', '0', expected=3)

    def test_operation_finish_and_reroute_preserve_history(self):
        self.register({'operations': {'start': [{'id': 'op-1', 'description': 'Installation running'}]}})
        evidence = self.p.artifact('inspection')
        self.register({'operations': {'finish': [{'id': 'op-1', 'reason': 'Actual process completed', 'evidence': evidence['path']}]}, 'reroute': {'stage': 'design', 'reason': 'User changed product flow', 'evidence': evidence['path']}})
        self.assertEqual(self.p.state['active_operations'], [])
        self.assertEqual(len(self.p.state['operation_history']), 2)
        self.register({'clear_reroute': {'reason': 'Updated agreed design has been recorded', 'evidence': evidence['path']}})
        self.assertIsNone(self.p.state['reroute'])
        self.assertEqual(len(self.p.state['reroute_history']), 2)

    def test_failed_or_rejected_records_are_registered_and_remain_blocking(self):
        self.p.finish_task()
        self.p.finish_delivery()
        ref = self.p.write('.vibe-flow/confirmations/reject.json', {'id': 'C-REJECT', 'contract': 'design', 'contract_sha256': self.p.state['contracts']['design']['sha256'], 'actor': 'user', 'decision': 'rejected', 'evidence': self.p.artifact('user-rejection')})
        self.register({'confirmations': [ref['path']]})
        self.p.call('check', '--delivery', expected=2)

    def test_contract_replacement_keeps_old_hash_and_plan_extension_impact(self):
        self.p.finish_task()
        old = self.p.state['contracts']['plan']
        plan = self.p.read(old['path'])
        plan['document'] = self.p.write('.vibe-flow/plan-v2.md', 'Append T2')
        plan['tasks'].append({'id': 'T2', 'document': self.p.write('.vibe-flow/tasks/T2.md', 'Run T2'), 'acceptance': ['A1'], 'depends_on': ['T1']})
        new = self.p.write('.vibe-flow/plan-v2.json', plan)
        self.register({'contracts': {'plan': new['path']}})
        self.assertIn(old, self.p.state['contract_history'])
        _, report = self.p.call('impact', expected=0)
        self.assertTrue(report['tasks'][0]['historical_pass_valid'])
        self.assertFalse(report['tasks'][1]['historical_pass_valid'])

    def test_stale_revision_and_lock_leave_state_unchanged(self):
        before = (self.p.root / '.vibe-flow/state.json').read_bytes()
        self.register({'operations': {'start': [{'id': 'op-1', 'description': 'Run'}]}}, revision=999, expected=4)
        self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())
        self.p.write('.vibe-flow/state.lock', 'Existing writer')
        self.register({'operations': {'start': [{'id': 'op-1', 'description': 'Run'}]}}, expected=2)
        self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())
        self.assertEqual((self.p.root / '.vibe-flow/state.lock').read_text(), 'Existing writer')

    def test_source_change_before_commit_aborts_atomic_registration(self):
        path = '.vibe-flow/transactions/race.json'
        self.p.write(path, {'id': 'race', 'operations': {'start': [{'id': 'op-1', 'description': 'Run'}]}})
        before = (self.p.root / '.vibe-flow/state.json').read_bytes()
        project = guard.Project(self.p.root)
        project.load(recovery=True)
        write = project.write_atomic
        def mutate(value, expected_raw, verify=None):
            self.p.write('app.py', 'print("changed during registration")')
            return write(value, expected_raw, verify=verify)
        with mock.patch.object(project, 'write_atomic', side_effect=mutate):
            with self.assertRaises(guard.Conflict):
                project.register(path, self.p.state['revision'])
        self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())
        self.assertFalse((self.p.root / '.vibe-flow/state.lock').exists())

    def test_partial_contract_registration_snapshot_and_replacement_are_atomic(self):
        with tempfile.TemporaryDirectory(prefix='vibe-initial-registration-') as root:
            fixture = Project(root)
            doc = fixture.write('.vibe-flow/requirements-v1.md', 'Synthetic requirement')
            req = fixture.write('.vibe-flow/requirements-v1.json', {'document': doc, 'acceptance': [{'id': 'A1', 'required': True}], 'hosts': [{'id': 'local'}]})
            path = '.vibe-flow/transactions/initial.json'
            fixture.write(path, {'id': 'initial', 'contracts': {'requirements': req['path']}})
            fixture.call('register', '--manifest', path, '--expect-revision', '0', expected=0)
            _, snapshot = fixture.call('snapshot', expected=0)
            self.assertEqual(snapshot['context']['requirements'], req['sha256'])
            self.assertIsNone(snapshot['context']['design'])
            self.assertFalse(snapshot['gate_eligible'])
            fixture.call('status', expected=2)

    def test_malformed_registered_evidence_is_diagnosed_without_traceback(self):
        ref = self.p.write('.vibe-flow/evidence/malformed.json', {'id': 'MALFORMED', 'kind': 'self_check'})
        self.p.state['evidence'].append(ref)
        self.p.save()
        _, result = self.p.call('diagnose', expected=2)
        self.assertIn('evidence.session_id', str(result['diagnostics']))
        _, snapshot = self.p.call('snapshot', expected=0)
        self.assertFalse(snapshot['gate_eligible'])

    def test_current_context_required_when_first_registering_disposition(self):
        ev, raw = self.attempt()
        report = self.recovery_report(ev, raw)
        self.p.write('app.py', 'print("new candidate")')
        self.register({'reviews': [report['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(report['path'])['id']}]}, expected=3)

    def test_implementation_producer_cannot_dispose_attempt(self):
        ev, raw = self.attempt()
        report = self.recovery_report(ev, raw, session_id='implementer-test-session')
        self.register({'reviews': [report['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(report['path'])['id']}]}, expected=3)

    def test_atomic_replace_failure_leaves_old_state_and_cleans_only_own_files(self):
        path = '.vibe-flow/transactions/replace-failure.json'
        self.p.write(path, {'id': 'replace-failure', 'operations': {'start': [{'id': 'op-1', 'description': 'Run'}]}})
        before = (self.p.root / '.vibe-flow/state.json').read_bytes()
        project = guard.Project(self.p.root)
        project.load(recovery=True)
        with mock.patch.object(guard.os, 'replace', side_effect=OSError('simulated replace failure')):
            with self.assertRaises(OSError):
                project.register(path, self.p.state['revision'])
        self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())
        self.assertFalse((self.p.root / '.vibe-flow/state.lock').exists())
        self.assertEqual(list((self.p.root / '.vibe-flow').glob('state-*.tmp')), [])

    def test_delivery_attempt_disposition_requires_all_host_evidence(self):
        self.p.finish_task()
        final = self.p.evidence('final_check')
        host = self.p.evidence('host_run')
        raw = self.detached_review([final, host], scope='delivery', timestamp=None, verdict='blocked', completed=False)
        self.register({'review_attempts': [{'id': 'attempt-1', 'path': raw['path'], 'scope': 'delivery', 'reason': 'Interrupted final review'}]})
        report = self.detached_review([final, raw], scope='delivery', attempt_resolutions=[{'attempt_id': 'attempt-1', 'reason': 'Rechecked', 'evidence': [self.p.artifact('recheck')]}])
        self.register({'reviews': [report['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(report['path'])['id']}]}, expected=3)
        full = self.detached_review([final, host, raw], scope='delivery', attempt_resolutions=[{'attempt_id': 'attempt-1', 'reason': 'Rechecked complete installed host', 'evidence': [self.p.artifact('recheck')]}])
        # The failed registration left the earlier original untouched; register it too.
        self.register({'reviews': [report['path'], full['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(full['path'])['id']}]})
        self.p.advance(delivery=True)
        self.p.call('status', expected=0)

    def test_duplicate_review_id_can_recover_without_rewriting_original(self):
        ev = self.p.evidence()
        self.p.review([ev], id='R-COLLISION')
        raw = self.detached_review([ev], completed=False, verdict='blocked')
        collided = self.p.read(raw['path'])
        collided['id'] = 'R-COLLISION'
        raw = self.p.write(raw['path'], collided)
        before = (self.p.root / raw['path']).read_bytes()
        self.register({'reviews': [raw['path']]}, expected=3)
        self.register({'review_attempts': [{'id': 'attempt-1', 'path': raw['path'], 'scope': 'task', 'task_id': 'T1', 'reason': 'Fresh reviewer reused a report id'}]})
        self.p.call('check', '--task', 'T1', expected=2)
        report = self.recovery_report(ev, raw)
        self.register({'reviews': [report['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(report['path'])['id']}]})
        self.p.call('check', '--task', 'T1', expected=0)
        self.assertEqual(before, (self.p.root / raw['path']).read_bytes())

    def test_missing_null_or_empty_id_keeps_parseable_task_scope(self):
        for bad_id in ('missing', None, ''):
            with self.subTest(id=bad_id), tempfile.TemporaryDirectory(prefix='vibe-raw-id-') as root:
                self.p = Project(root).setup()
                ev = self.p.evidence()
                ref = self.detached_review([ev], completed=False, verdict='blocked')
                data = self.p.read(ref['path'])
                if bad_id == 'missing':
                    data.pop('id')
                else:
                    data['id'] = bad_id
                raw = self.p.write(ref['path'], data)
                before = (self.p.root / raw['path']).read_bytes()
                self.register({'review_attempts': [{'id': 'attempt-1', 'path': raw['path'], 'scope': 'task', 'task_id': 'T1', 'reason': 'Raw id invalid; task scope intact'}]})
                report = self.recovery_report(ev, raw)
                self.register({'reviews': [report['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(report['path'])['id']}]})
                self.p.call('check', '--task', 'T1', expected=0)
                self.assertEqual(before, (self.p.root / raw['path']).read_bytes())

    def test_raw_attempt_reviewer_cannot_be_reused_for_delivery(self):
        ev, raw = self.attempt(session_id='old-raw-review-session')
        report = self.recovery_report(ev, raw)
        self.register({'reviews': [report['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(report['path'])['id']}]})
        self.p.advance()
        final = self.p.evidence('final_check')
        host = self.p.evidence('host_run')
        reused = self.detached_review([final, host], scope='delivery', session_id='old-raw-review-session')
        before = (self.p.root / '.vibe-flow/state.json').read_bytes()
        self.register({'reviews': [reused['path']]}, expected=3)
        self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())
        self.register({'review_attempts': [{'id': 'attempt-2', 'path': reused['path'], 'scope': 'delivery', 'reason': 'Repeated reviewer session rejected'}]})
        fresh = self.detached_review([final, host, reused], scope='delivery', attempt_resolutions=[{'attempt_id': 'attempt-2', 'reason': 'New independent delivery review', 'evidence': [self.p.artifact('full-review')]}])
        self.register({'reviews': [fresh['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-2', 'review_id': self.p.read(fresh['path'])['id']}]})
        self.p.advance(delivery=True)
        self.p.call('status', expected=0)

    def test_late_duplicate_session_attempt_does_not_poison_old_valid_review(self):
        ev = self.p.evidence()
        self.p.review([ev], session_id='first-reviewer')
        raw = self.detached_review([ev], session_id='first-reviewer', completed=False, verdict='blocked')
        self.register({'review_attempts': [{'id': 'attempt-1', 'path': raw['path'], 'scope': 'task', 'task_id': 'T1', 'reason': 'Late invalid review reused session'}]})
        report = self.recovery_report(ev, raw)
        self.register({'reviews': [report['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(report['path'])['id']}]})
        self.p.call('check', '--task', 'T1', expected=0)
        self.assertEqual(len(self.p.state['reviews']), 2)

    def test_control_files_and_aliases_cannot_be_persistent_refs(self):
        self.register({'operations': {'start': [{'id': 'op-1', 'description': 'Inspect actual operation'}]}})
        self.p.write('.vibe-flow/state.lock', 'Existing writer metadata')
        self.p.write('.vibe-flow/state-review.tmp', 'Interrupted temporary state')
        paths = ['.vibe-flow/state.json', '.vibe-flow/./state.json', '.vibe-flow/state.lock', '.vibe-flow/state-review.tmp']
        for source, alias in [('.vibe-flow/state.json', '.vibe-flow/state-alias.txt'), ('.vibe-flow/state.lock', '.vibe-flow/lock-alias.txt'), ('.vibe-flow/state-review.tmp', '.vibe-flow/temp-alias.txt')]:
            os.link(self.p.root / source, self.p.root / alias)
            paths.append(alias)
        before = (self.p.root / '.vibe-flow/state.json').read_bytes()
        for path in paths:
            _, result = self.register({'operations': {'finish': [{'id': 'op-1', 'reason': 'Bad mutable control evidence', 'evidence': path}]}}, expected=3)
            self.assertIn('mutable workflow control', result['message'])
            self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())
        (self.p.root / '.vibe-flow/state.lock').unlink()
        copyref = self.p.write('.vibe-flow/artifacts/state-v1.json', before.decode('utf-8'))
        self.register({'operations': {'finish': [{'id': 'op-1', 'reason': 'Immutable state snapshot retained', 'evidence': copyref['path']}]}})
        self.p.call('diagnose', expected=0)
        self.register({'operations': {'start': [{'id': 'op-2', 'description': 'Next operation'}]}})

    def test_nested_mutable_refs_in_evidence_and_review_are_rejected(self):
        ev = self.p.evidence()
        data = self.p.read(ev['path'])
        data['id'] = 'BAD-CONTROL-REF'
        data['acceptance'][0]['artifact'] = self.p.ref('.vibe-flow/state.json')
        bad = self.p.write('.vibe-flow/evidence/bad-control.json', data)
        before = (self.p.root / '.vibe-flow/state.json').read_bytes()
        self.register({'evidence': [bad['path']]}, expected=3)
        self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())
        report = self.detached_review([ev], inputs=[*self.p.state['contracts'].values(), ev, self.p.ref('.vibe-flow/state.json')])
        before = (self.p.root / '.vibe-flow/state.json').read_bytes()
        self.register({'reviews': [report['path']]}, expected=3)
        self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())

    def test_delivery_disposition_reopens_on_source_change_then_current_review_recovers(self):
        self.p.finish_task()
        final = self.p.evidence('final_check')
        host = self.p.evidence('host_run')
        raw = self.detached_review([final, host], scope='delivery', timestamp=None, completed=False, verdict='blocked')
        self.register({'review_attempts': [{'id': 'attempt-1', 'path': raw['path'], 'scope': 'delivery', 'reason': 'Interrupted delivery review'}]})
        first = self.detached_review([final, host, raw], scope='delivery', attempt_resolutions=[{'attempt_id': 'attempt-1', 'reason': 'Current full recovery', 'evidence': [self.p.artifact('full-recovery')]}])
        self.register({'reviews': [first['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(first['path'])['id']}]})
        self.p.advance(delivery=True)
        self.p.write('app.py', 'print("new candidate")')
        _, snapshot = self.p.call('snapshot', expected=0)
        self.assertEqual(snapshot['pending_attempts'], ['attempt-1'])
        self.assertFalse(snapshot['gate_eligible'])
        final2 = self.p.evidence('final_check')
        host2 = self.p.evidence('host_run')
        self.p.review([final2, host2], scope='delivery')
        self.p.call('check', '--delivery', expected=2)
        current = self.detached_review([final2, host2, raw], scope='delivery', attempt_resolutions=[{'attempt_id': 'attempt-1', 'reason': 'Full current candidate review read original', 'evidence': [self.p.artifact('v2-recovery')]}])
        self.register({'reviews': [current['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(current['path'])['id']}]})
        self.p.advance(delivery=True)
        self.p.call('status', expected=0)
        self.assertEqual(len(self.p.state['attempt_dispositions']), 2)

    def test_task_disposition_survives_source_change_with_valid_history(self):
        ev, raw = self.attempt()
        report = self.recovery_report(ev, raw)
        self.register({'reviews': [report['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(report['path'])['id']}]})
        self.p.advance()
        self.p.write('app.py', 'print("new candidate")')
        _, snapshot = self.p.call('snapshot', expected=0)
        self.assertEqual(snapshot['pending_attempts'], [])
        _, impact = self.p.call('impact', expected=0)
        self.assertTrue(impact['tasks'][0]['historical_pass_valid'])
        self.p.finish_delivery()
        self.p.call('status', expected=0)

    def test_delivery_disposition_reopens_on_product_contract_change(self):
        self.p.finish_task()
        final = self.p.evidence('final_check')
        host = self.p.evidence('host_run')
        raw = self.detached_review([final, host], scope='delivery', timestamp=None, completed=False, verdict='blocked')
        self.register({'review_attempts': [{'id': 'attempt-1', 'path': raw['path'], 'scope': 'delivery', 'reason': 'Interrupted delivery review'}]})
        report = self.detached_review([final, host, raw], scope='delivery', attempt_resolutions=[{'attempt_id': 'attempt-1', 'reason': 'Full recovery', 'evidence': [self.p.artifact('recovery')]}])
        self.register({'reviews': [report['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(report['path'])['id']}]})
        self.p.advance(delivery=True)
        req = self.p.read(self.p.state['contracts']['requirements']['path'])
        req['document'] = self.p.write('.vibe-flow/requirements-v2.md', 'Changed product requirement')
        ref = self.p.write('.vibe-flow/requirements-v2.json', req)
        self.register({'contracts': {'requirements': ref['path']}})
        _, result = self.p.call('snapshot', expected=0)
        self.assertEqual(result['pending_attempts'], ['attempt-1'])
        self.assertFalse(result['gate_eligible'])
        self.p.call('check', '--delivery', expected=2)

    def test_array_and_object_sessions_return_diagnostics_for_registration_and_legacy_state(self):
        for value in ([], {}):
            with self.subTest(session=value), tempfile.TemporaryDirectory(prefix='vibe-bad-session-') as root:
                self.p = Project(root).setup()
                ev = self.p.evidence()
                data = self.p.read(ev['path'])
                data.update(id='BAD-SESSION', session_id=value)
                bad = self.p.write('.vibe-flow/evidence/bad-session.json', data)
                before = (self.p.root / '.vibe-flow/state.json').read_bytes()
                self.register({'evidence': [bad['path']]}, expected=3)
                self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())
                self.p.state['evidence'].append(bad)
                self.p.save()
                before = (self.p.root / '.vibe-flow/state.json').read_bytes()
                _, result = self.p.call('diagnose', expected=2)
                self.assertIn('evidence.session_id', str(result['diagnostics']))
                _, snapshot = self.p.call('snapshot', expected=0)
                self.assertFalse(snapshot['gate_eligible'])
                self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())

    def archive_review(self, review, source='app.py', include_review=False):
        _, snapshot = self.p.call('snapshot', expected=0)
        snapref = self.p.write('.vibe-flow/source-archives/snapshot-' + str(self.tx + 1) + '.json', snapshot)
        archive = self.p.write('.vibe-flow/source-archives/source-' + str(self.tx + 1) + '.txt', (self.p.root / source).read_text(encoding='utf-8'))
        entry = {'review_id': self.p.read(review['path'])['id'], 'snapshot': snapref['path'], 'archives': [{'source': source, 'archive': archive['path']}]}
        manifest = {'source_archives': [entry]}
        if include_review:
            manifest['reviews'] = [review['path']]
        self.register(manifest)
        return archive

    def test_explicit_source_archive_preserves_old_review_and_task_history(self):
        ev = self.p.evidence()
        source = self.p.ref('app.py')
        review = self.detached_review([ev, source])
        raw_before = (self.p.root / review['path']).read_bytes()
        archive = self.archive_review(review, include_review=True)
        self.p.advance()
        self.p.finish_delivery()
        self.p.write('app.py', 'print("T2 changes implementation")')
        _, impact = self.p.call('impact', expected=0)
        self.assertTrue(impact['tasks'][0]['historical_pass_valid'])
        self.assertFalse(impact['delivery']['current_pass_valid'])
        self.register({'operations': {'start': [{'id': 'T2', 'description': 'New slice uses changed source'}]}})
        self.assertEqual(raw_before, (self.p.root / review['path']).read_bytes())
        self.assertEqual(source['sha256'], self.p.ref(archive['path'])['sha256'])

    def test_source_archive_can_be_added_to_already_registered_current_review(self):
        ev = self.p.evidence()
        review = self.p.review([ev, self.p.ref('app.py')])
        self.archive_review(review)
        self.p.advance()
        self.p.write('app.py', 'print("new candidate")')
        _, impact = self.p.call('impact', expected=0)
        self.assertTrue(impact['tasks'][0]['historical_pass_valid'])

    def test_archive_corruption_or_deletion_remains_a_protocol_error(self):
        for delete in (False, True):
            with self.subTest(delete=delete), tempfile.TemporaryDirectory(prefix='vibe-source-archive-') as root:
                self.p = Project(root).setup()
                ev = self.p.evidence()
                review = self.p.review([ev, self.p.ref('app.py')])
                archive = self.archive_review(review)
                if delete:
                    (self.p.root / archive['path']).unlink()
                else:
                    self.p.write(archive['path'], 'corrupted copy')
                _, result = self.p.call('snapshot', expected=0)
                self.assertFalse(result['gate_eligible'])
                self.assertIn('source_archives', str(result['diagnostics']))
                self.p.call('check', '--task', 'T1', expected=3)

    def test_archives_cannot_register_stale_new_review_or_wrong_snapshot(self):
        ev = self.p.evidence()
        _, snapshot = self.p.call('snapshot', expected=0)
        snap = self.p.write('.vibe-flow/source-archives/snapshot.json', snapshot)
        archive = self.p.write('.vibe-flow/source-archives/app.py', (self.p.root / 'app.py').read_text())
        review = self.detached_review([ev, self.p.ref('app.py')])
        self.p.write('app.py', 'print("candidate changed before report registration")')
        before = (self.p.root / '.vibe-flow/state.json').read_bytes()
        self.register({'reviews': [review['path']], 'source_archives': [{'review_id': self.p.read(review['path'])['id'], 'snapshot': snap['path'], 'archives': [{'source': 'app.py', 'archive': archive['path']}]}]}, expected=3)
        self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())
        self.assertFalse(self.p.state.get('source_archives'))

    def test_source_archive_cannot_map_workflow_evidence_or_unread_source(self):
        ev = self.p.evidence()
        review = self.p.review([ev])
        _, snapshot = self.p.call('snapshot', expected=0)
        snap = self.p.write('.vibe-flow/source-archives/snapshot.json', snapshot)
        for source in (ev['path'], 'app.py'):
            archive = self.p.write('.vibe-flow/source-archives/copy-' + str(self.tx + 1) + '.txt', (self.p.root / source).read_text())
            self.register({'source_archives': [{'review_id': self.p.read(review['path'])['id'], 'snapshot': snap['path'], 'archives': [{'source': source, 'archive': archive['path']}]}]}, expected=3)
        self.assertFalse(self.p.state.get('source_archives'))

    def test_mapping_does_not_override_finding_evidence_or_new_report_source(self):
        ev = self.p.evidence()
        source = self.p.ref('app.py')
        review = self.p.review([ev, source])
        self.archive_review(review)
        self.p.advance()
        self.p.write('app.py', 'print("new source")')
        new_ev = self.p.evidence()
        # Old report mapping is exact to its original immutable ref, not a global hash fallback.
        stale = self.detached_review([new_ev, source])
        before = (self.p.root / '.vibe-flow/state.json').read_bytes()
        self.register({'reviews': [stale['path']]}, expected=3)
        self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())
        probe = guard.Project(self.p.root)
        probe.load(recovery=True)
        with self.assertRaises(guard.Invalid):
            probe.read_ref(source, 'finding evidence', as_json=False)

    def test_old_archived_review_does_not_make_new_valid_failure_an_attempt(self):
        ev = self.p.evidence()
        review = self.p.review([ev, self.p.ref('app.py')])
        self.archive_review(review)
        self.p.advance()
        self.p.write('app.py', 'print("new source")')
        current = self.p.evidence()
        failed = self.detached_review([current], verdict='fail', completed=True)
        self.register({'review_attempts': [{'id': 'must-stay-review', 'path': failed['path'], 'scope': 'task', 'task_id': 'T1', 'reason': 'Valid failure cannot become an attempt'}]}, expected=3)
        self.register({'reviews': [failed['path']]})
        self.p.call('check', '--task', 'T1', expected=2)

    def test_task_attempt_recovery_with_source_archive_can_continue_after_source_change(self):
        ev, raw = self.attempt()
        report = self.recovery_report(ev, raw, inputs=[*self.p.state['contracts'].values(), ev, raw, self.p.ref('app.py')])
        self.archive_review(report, include_review=True)
        self.register({'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(report['path'])['id']}]})
        self.p.advance()
        self.p.write('app.py', 'print("next slice")')
        _, snapshot = self.p.call('snapshot', expected=0)
        self.assertEqual(snapshot['pending_attempts'], [])
        self.assertEqual(snapshot['diagnostics'], [])
        self.register({'operations': {'start': [{'id': 'T2', 'description': 'Next source change'}]}})

    def test_raw_attempt_session_cannot_produce_any_later_evidence_kind(self):
        for kind in ('self_check', 'final_check', 'host_run'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory(prefix='vibe-roles-') as root:
                self.p = Project(root).setup()
                ev, raw = self.attempt(session_id='raw-reviewer')
                later = self.p.evidence(kind)
                self.p.state['evidence'].pop()
                self.p.save()
                obj = self.p.read(later['path'])
                obj['session_id'] = 'raw-reviewer'
                later = self.p.write(later['path'], obj)
                before = (self.p.root / '.vibe-flow/state.json').read_bytes()
                _, result = self.register({'evidence': [later['path']]}, expected=3)
                self.assertIn('raw reviewer session cannot produce subsequent evidence', result['message'])
                self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())

    def test_attempt_and_evidence_same_transaction_cannot_switch_roles(self):
        ev = self.p.evidence()
        raw = self.detached_review([ev], session_id='raw-reviewer', timestamp=None, completed=False, verdict='blocked')
        obj = self.p.read(ev['path'])
        obj.update(id='E-LATER', session_id='raw-reviewer')
        later = self.p.write('.vibe-flow/evidence/E-LATER.json', obj)
        self.register({'evidence': [later['path']], 'review_attempts': [{'id': 'attempt-1', 'path': raw['path'], 'scope': 'task', 'task_id': 'T1', 'reason': 'Same transaction reviewer to producer'}]}, expected=3)
        self.assertFalse(self.p.state.get('review_attempts'))

    def test_earlier_producer_accidental_raw_self_review_remains_recoverable(self):
        ev, raw = self.attempt(session_id='implementer-test-session')
        self.assertEqual(self.p.state['review_attempts'][0]['evidence_count'], len(self.p.state['evidence']))
        report = self.recovery_report(ev, raw)
        self.register({'reviews': [report['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(report['path'])['id']}]})
        self.p.call('check', '--task', 'T1', expected=0)

    def legacy_attempt_fixture(self, original_producer=False):
        # Build the documented v3 shape at first creation; never alter an existing record.
        # This portable synthetic fixture tests compatibility, not real review provenance.
        def old_register(ident, body):
            path = '.vibe-flow/transactions/' + ident + '.json'
            manifest = self.p.write(path, dict(id=ident, **body))
            project = guard.Project(self.p.root)
            project.load(recovery=True)
            updated = copy.deepcopy(project.state)
            files = []
            for name in body.get('evidence', []):
                ref = self.p.ref(name)
                updated['evidence'].append(ref)
                files.append(ref)
            for entry in body.get('review_attempts', []):
                ref = self.p.ref(entry['path'])
                files.append(ref)
                updated.setdefault('review_attempts', []).append({'id': entry['id'], 'raw': ref,
                    'scope': entry['scope'], 'task_id': entry['task_id'], 'reason': entry['reason'],
                    'validation_error': 'review.timestamp must be a nonempty string',
                    'recorded_at': guard.now(), 'review_count': len(updated['reviews'])})
            updated['revision'] += 1
            updated.setdefault('transactions', []).append({'id': ident, 'manifest': manifest,
                'files': files, 'recorded_at': guard.now(), 'revision': updated['revision']})
            project.write_atomic(updated, project.state_raw)
            self.p.state = self.p.read('.vibe-flow/state.json')
        ev = self.p.evidence()
        self.p.state['evidence'].pop()
        self.p.save()
        old_register('old-evidence', {'evidence': [ev['path']]})
        session = 'implementer-test-session' if original_producer else 'old-raw-reviewer'
        raw = self.detached_review([ev], timestamp=None, completed=False, verdict='blocked', session_id=session)
        old_register('old-attempt', {'review_attempts': [{'id': 'attempt-1', 'path': raw['path'], 'scope': 'task', 'task_id': 'T1', 'reason': 'Actual old v3 registration'}]})
        self.assertNotIn('evidence_count', self.p.state['review_attempts'][0])
        return ev, raw, old_register

    def test_v3_earlier_producer_history_recovers_without_metadata_migration(self):
        ev, raw, _ = self.legacy_attempt_fixture(original_producer=True)
        before = (self.p.root / raw['path']).read_bytes()
        report = self.recovery_report(ev, raw)
        self.register({'reviews': [report['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(report['path'])['id']}]})
        self.p.call('check', '--task', 'T1', expected=0)
        self.assertNotIn('evidence_count', self.p.state['review_attempts'][0])
        self.assertEqual(before, (self.p.root / raw['path']).read_bytes())

    def test_v3_later_raw_reviewer_production_is_detected_from_original_transactions(self):
        ev, raw, old_register = self.legacy_attempt_fixture()
        obj = self.p.read(ev['path'])
        obj.update(id='E-LEGACY-LATER', session_id='old-raw-reviewer')
        later = self.p.write('.vibe-flow/evidence/E-LEGACY-LATER.json', obj)
        old_register('old-later-evidence', {'evidence': [later['path']]})
        before = (self.p.root / '.vibe-flow/state.json').read_bytes()
        _, result = self.p.call('diagnose', expected=2)
        self.assertIn('raw reviewer session cannot produce subsequent evidence', str(result['diagnostics']))
        self.p.call('check', '--task', 'T1', expected=3)
        self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())

    def test_external_contract_document_and_task_card_cannot_be_source_archived(self):
        for role in ('contract', 'document', 'task'):
            with self.subTest(role=role), tempfile.TemporaryDirectory(prefix='vibe-semantic-role-') as root:
                self.p = Project(root).setup()
                plan = self.p.read(self.p.state['contracts']['plan']['path'])
                if role == 'contract':
                    planref = self.p.write('docs/plan-v2.json', plan)
                    source = planref['path']
                elif role == 'document':
                    source = 'docs/plan-v2.md'
                    plan['document'] = self.p.write(source, 'Immutable plan body outside workflow directory')
                    planref = self.p.write('.vibe-flow/contracts/plan-v2.json', plan)
                else:
                    source = 'docs/T1-v2.md'
                    plan['tasks'][0]['document'] = self.p.write(source, 'Immutable task card outside workflow directory')
                    planref = self.p.write('.vibe-flow/contracts/plan-v2.json', plan)
                self.register({'contracts': {'plan': planref['path']}})
                ev = self.p.evidence()
                inputs = [ev] if role == 'contract' else [ev, self.p.ref(source)]
                review = self.p.review(inputs)
                _, snapshot = self.p.call('snapshot', expected=0)
                snap = self.p.write('.vibe-flow/source-archives/semantic-snapshot.json', snapshot)
                archive = self.p.write('.vibe-flow/source-archives/semantic-copy.txt', (self.p.root / source).read_text())
                before = (self.p.root / '.vibe-flow/state.json').read_bytes()
                _, result = self.register({'source_archives': [{'review_id': self.p.read(review['path'])['id'], 'snapshot': snap['path'], 'archives': [{'source': source, 'archive': archive['path']}]}]}, expected=3)
                self.assertIn('immutable workflow role', result['message'])
                self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())

    def test_external_confirmation_failure_and_finding_artifacts_cannot_be_archived(self):
        for role in ('confirmation', 'failed-check', 'finding'):
            with self.subTest(role=role), tempfile.TemporaryDirectory(prefix='vibe-external-proof-') as root:
                self.p = Project(root).setup()
                source = 'docs/immutable-proof.txt'
                proof = self.p.write(source, 'Actual immutable proof fixture')
                ev = self.p.evidence()
                if role == 'confirmation':
                    conf = self.p.write('.vibe-flow/confirmations/C-REJECT.json', {'id': 'C-REJECT', 'contract': 'design', 'contract_sha256': self.p.state['contracts']['design']['sha256'], 'actor': 'user', 'decision': 'rejected', 'evidence': proof})
                    self.register({'confirmations': [conf['path']]})
                    review = self.p.review([ev, proof], verdict='fail')
                elif role == 'failed-check':
                    data = self.p.read(ev['path'])
                    data['acceptance'][0].update(result='fail', artifact=proof)
                    self.p.state['evidence'][-1] = self.p.write(ev['path'], data)
                    self.p.save()
                    ev = self.p.state['evidence'][-1]
                    review = self.p.review([ev, proof], verdict='fail')
                else:
                    finding = {'id': 'F1', 'severity': 'blocker', 'requirement': 'A1', 'evidence': [proof], 'impact': 'Missing behavior', 'fix': 'Repair', 'retest': 'Run fixture', 'route': 'build'}
                    review = self.p.review([ev, proof], verdict='fail', findings=[finding])
                _, snapshot = self.p.call('snapshot', expected=0)
                snap = self.p.write('.vibe-flow/source-archives/semantic-snapshot.json', snapshot)
                archive = self.p.write('.vibe-flow/source-archives/semantic-copy.txt', (self.p.root / source).read_text())
                self.register({'source_archives': [{'review_id': self.p.read(review['path'])['id'], 'snapshot': snap['path'], 'archives': [{'source': source, 'archive': archive['path']}]}]}, expected=3)
                self.p.call('check', '--task', 'T1', expected=2)

    def test_normal_docs_source_can_archive_but_role_alias_cannot(self):
        source = 'docs/runtime-config.txt'
        self.p.write(source, 'runtime=true')
        ev = self.p.evidence()
        review = self.p.review([ev, self.p.ref(source)])
        self.archive_review(review, source=source)
        self.p.advance()
        self.p.write(source, 'runtime=false')
        _, impact = self.p.call('impact', expected=0)
        self.assertTrue(impact['tasks'][0]['historical_pass_valid'])
        contract = self.p.state['contracts']['requirements']['path']
        alias = 'docs/contract-alias.json'
        os.link(self.p.root / contract, self.p.root / alias)
        new_ev = self.p.evidence()
        next_review = self.p.review([new_ev, self.p.ref(alias)])
        _, snapshot = self.p.call('snapshot', expected=0)
        snap = self.p.write('.vibe-flow/source-archives/alias-snapshot.json', snapshot)
        archive = self.p.write('.vibe-flow/source-archives/alias-copy.json', (self.p.root / alias).read_text())
        self.register({'source_archives': [{'review_id': self.p.read(next_review['path'])['id'], 'snapshot': snap['path'], 'archives': [{'source': alias, 'archive': archive['path']}]}]}, expected=3)

    def test_disposed_raw_reviewer_still_cannot_produce_new_evidence(self):
        ev, raw = self.attempt(session_id='old-raw-reviewer')
        report = self.recovery_report(ev, raw)
        self.register({'reviews': [report['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(report['path'])['id']}]})
        self.p.advance()
        final = self.p.evidence('final_check')
        self.p.state['evidence'].pop()
        self.p.save()
        data = self.p.read(final['path'])
        data['session_id'] = 'old-raw-reviewer'
        final = self.p.write(final['path'], data)
        self.register({'evidence': [final['path']]}, expected=3)

    def test_new_external_evidence_role_blocks_archive_in_same_transaction(self):
        source = 'docs/result.txt'
        proof = self.p.write(source, 'Execution log has immutable evidence semantics')
        ev = self.p.evidence()
        review = self.p.review([ev, proof])
        _, snapshot = self.p.call('snapshot', expected=0)
        snap = self.p.write('.vibe-flow/source-archives/combined-snapshot.json', snapshot)
        archive = self.p.write('.vibe-flow/source-archives/combined-copy.txt', (self.p.root / source).read_text())
        data = self.p.read(ev['path'])
        data['id'] = 'E-SEMANTIC'
        data['acceptance'][0]['artifact'] = proof
        new_ev = self.p.write('.vibe-flow/evidence/E-SEMANTIC.json', data)
        before = (self.p.root / '.vibe-flow/state.json').read_bytes()
        _, result = self.register({'evidence': [new_ev['path']], 'source_archives': [{'review_id': self.p.read(review['path'])['id'], 'snapshot': snap['path'], 'archives': [{'source': source, 'archive': archive['path']}]}]}, expected=3)
        self.assertIn('immutable workflow role', result['message'])
        self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())

    def archived_fixture(self):
        ev = self.p.evidence()
        report = self.p.review([ev, self.p.ref('app.py')])
        self.archive_review(report)
        return ev

    def test_review_null_list_or_missing_context_with_archive_is_structured_and_recoverable(self):
        for value in (None, [], 'missing'):
            with self.subTest(context=value), tempfile.TemporaryDirectory(prefix='vibe-shape-review-') as root:
                self.p = Project(root).setup()
                ev = self.archived_fixture()
                raw = self.detached_review([ev])
                data = self.p.read(raw['path'])
                if value == 'missing':
                    data.pop('context')
                else:
                    data['context'] = value
                raw = self.p.write(raw['path'], data)
                original = (self.p.root / raw['path']).read_bytes()
                before = (self.p.root / '.vibe-flow/state.json').read_bytes()
                _, result = self.register({'reviews': [raw['path']]}, expected=3)
                self.assertIn('review.context must be an object', result['message'])
                self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())
                self.register({'review_attempts': [{'id': 'attempt-1', 'path': raw['path'], 'scope': 'task', 'task_id': 'T1', 'reason': 'Malformed context retains task scope'}]})
                report = self.recovery_report(ev, raw)
                self.register({'reviews': [report['path']], 'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': self.p.read(report['path'])['id']}]})
                self.p.call('check', '--task', 'T1', expected=0)
                self.assertEqual(original, (self.p.root / raw['path']).read_bytes())

    def test_semantic_scanner_rejects_nested_review_shapes_without_traceback(self):
        cases = [('inputs', None), ('inputs', [None]), ('findings', None), ('findings', [None]),
                 ('resolutions', [None]), ('attempt_resolutions', [None]),
                 ('findings', [{'id': 'F1', 'evidence': None}])]
        for field, value in cases:
            with self.subTest(field=field, value=value), tempfile.TemporaryDirectory(prefix='vibe-shape-nested-review-') as root:
                self.p = Project(root).setup()
                ev = self.archived_fixture()
                raw = self.detached_review([ev])
                data = self.p.read(raw['path'])
                data[field] = value
                raw = self.p.write(raw['path'], data)
                before = (self.p.root / '.vibe-flow/state.json').read_bytes()
                _, result = self.register({'reviews': [raw['path']]}, expected=3)
                self.assertEqual(result['error'], 'invalid_protocol')
                self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())

    def test_semantic_scanner_rejects_evidence_container_shapes_without_traceback(self):
        cases = [('self_check', 'acceptance', None), ('self_check', 'acceptance', 'missing'),
                 ('self_check', 'acceptance', [None]), ('self_check', 'artifacts', {}),
                 ('host_run', 'installation', None), ('host_run', 'installation', []),
                 ('host_run', 'launch', None), ('host_run', 'actions', None),
                 ('host_run', 'actions', [None])]
        for kind, field, value in cases:
            with self.subTest(kind=kind, field=field, value=value), tempfile.TemporaryDirectory(prefix='vibe-shape-evidence-') as root:
                self.p = Project(root).setup()
                self.archived_fixture()
                ref = self.p.evidence(kind)
                self.p.state['evidence'].pop()
                self.p.save()
                data = self.p.read(ref['path'])
                if value == 'missing':
                    data.pop(field)
                else:
                    data[field] = value
                ref = self.p.write(ref['path'], data)
                before = (self.p.root / '.vibe-flow/state.json').read_bytes()
                _, result = self.register({'evidence': [ref['path']]}, expected=3)
                self.assertEqual(result['error'], 'invalid_protocol')
                self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())

    def test_semantic_scanner_rejects_confirmation_ref_shapes_without_traceback(self):
        for value in (None, [], 'missing'):
            with self.subTest(evidence=value), tempfile.TemporaryDirectory(prefix='vibe-shape-confirmation-') as root:
                self.p = Project(root).setup()
                self.archived_fixture()
                data = {'id': 'C-SHAPE', 'contract': 'design', 'contract_sha256': self.p.state['contracts']['design']['sha256'], 'actor': 'user', 'decision': 'rejected'}
                if value != 'missing':
                    data['evidence'] = value
                ref = self.p.write('.vibe-flow/confirmations/C-SHAPE.json', data)
                before = (self.p.root / '.vibe-flow/state.json').read_bytes()
                _, result = self.register({'confirmations': [ref['path']]}, expected=3)
                self.assertEqual(result['error'], 'invalid_protocol')
                self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())

    def test_legacy_malformed_review_with_archive_keeps_readonly_diagnostics(self):
        ev = self.archived_fixture()
        ref = self.detached_review([ev])
        data = self.p.read(ref['path'])
        data['context'] = None
        ref = self.p.write(ref['path'], data)
        self.p.state['reviews'].append(ref)
        self.p.save()
        before = (self.p.root / '.vibe-flow/state.json').read_bytes()
        _, diagnose = self.p.call('diagnose', expected=2)
        self.assertIn('review.context must be an object', str(diagnose['diagnostics']))
        _, snapshot = self.p.call('snapshot', expected=0)
        self.assertFalse(snapshot['gate_eligible'])
        self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())

    def test_two_writers_cannot_lose_an_update(self):
        processes = []
        for index in range(2):
            path = f'.vibe-flow/transactions/concurrent-{index}.json'
            self.p.write(path, {'id': f'concurrent-{index}', 'operations': {'start': [{'id': f'op-{index}', 'description': 'Run'}]}})
            processes.append(subprocess.Popen([sys.executable, '-B', str(SCRIPT), '--project', str(self.p.root), 'register', '--manifest', path, '--expect-revision', str(self.p.state['revision'])], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
        results = []
        for proc in processes:
            stdout, stderr = proc.communicate(timeout=15)
            results.append((proc.returncode, json.loads(stdout)))
        self.assertEqual(sum(code == 0 for code, _ in results), 1, results)
        self.assertTrue(all(code in (0, 2, 4) for code, _ in results), results)
        self.assertEqual(len(self.p.read('.vibe-flow/state.json')['active_operations']), 1)


if __name__ == '__main__':
    unittest.main()
