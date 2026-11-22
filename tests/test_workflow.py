"""Behavior tests use synthetic fixtures, not product acceptance evidence."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'workflow.py'

class Project:
    def __init__(self, root):
        self.root = Path(root)
        self.n = 0
        self.call('init', expected=0)
        self.write('app.py', 'print("vibe fixture")\n')
        self.state = self.read('.vibe-flow/state.json')

    def write(self, name, value):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        if not isinstance(value, str):
            value = json.dumps(value, ensure_ascii=False, indent=2) + '\n'
        p.write_text(value, encoding='utf-8')
        return self.ref(name)

    def ref(self, name):
        return {'path': name, 'sha256': hashlib.sha256((self.root / name).read_bytes()).hexdigest()}

    def read(self, name):
        return json.loads((self.root / name).read_text(encoding='utf-8-sig'))

    def save(self):
        self.write('.vibe-flow/state.json', self.state)

    def call(self, *args, expected=None):
        p = subprocess.run([sys.executable, str(SCRIPT), '--project', str(self.root), *args], capture_output=True, text=True, encoding='utf-8')
        try:
            out = json.loads(p.stdout)
        except Exception as exc:
            raise AssertionError(f'Non-JSON output {p.returncode}: {p.stdout} {p.stderr}') from exc
        if expected is not None and p.returncode != expected:
            raise AssertionError(f'Expected {expected}, got {p.returncode}: {out} {p.stderr}')
        return p.returncode, out

    def contract(self, name, data):
        data = dict(data)
        data['document'] = self.write(f'.vibe-flow/{name}.md', f'# {name}\nSynthetic acceptance fixture.\n')
        ref = self.write(f'.vibe-flow/{name}.json', data)
        self.state['contracts'][name] = ref
        self.save()
        return ref

    def confirm(self, name):
        self.n += 1
        ref = self.write(f'.vibe-flow/confirmations/C{self.n}.json', {
            'id': f'C{self.n}', 'contract': name,
            'contract_sha256': self.state['contracts'][name]['sha256'],
            'decision': 'approved', 'actor': 'user',
            'evidence': self.write(f'.vibe-flow/confirmations/U{self.n}.txt', 'Synthetic test confirmation; not a real user approval.')})
        self.state['confirmations'].append(ref)
        self.save()

    def setup(self, hosts=None):
        req = self.contract('requirements', {'acceptance': [{'id': 'A1', 'required': True}], 'hosts': [{'id': h} for h in (hosts or ['local'])], 'source_excludes': []})
        self.confirm('requirements')
        des = self.contract('design', {'requirements_sha256': req['sha256']})
        self.confirm('design')
        self.contract('plan', {'requirements_sha256': req['sha256'], 'design_sha256': des['sha256'], 'tasks': [{'id': 'T1', 'document': self.write('.vibe-flow/tasks/T1-v1.md', '# T1\nRun fixture and observe its result.'), 'depends_on': [], 'acceptance': ['A1'], 'outcome': 'Run fixture', 'run': 'python app.py'}]})
        return self

    def context(self):
        _, out = self.call('snapshot', expected=0)
        return out['context']

    def artifact(self, label):
        self.n += 1
        return self.write(f'.vibe-flow/artifacts/{label}-{self.n}.txt', 'Synthetic fixture output for guardrail unit test.\n')

    def evidence(self, kind='self_check', host='local', context=None):
        self.n += 1
        id_ = f'E{self.n}'
        data = {'id': id_, 'kind': kind, 'session_id': 'implementer-test-session', 'context': context or self.context(),
                'timestamp': '2026-09-12T12:00:00Z', 'environment': 'synthetic unittest environment',
                'acceptance': [{'id': 'A1', 'result': 'pass', 'command': 'python app.py', 'expected': 'vibe fixture', 'actual': 'vibe fixture', 'artifact': self.artifact('result')}]}
        if kind == 'self_check':
            data['task_id'] = 'T1'
        if kind == 'host_run':
            data['host_id'] = host
            data['installation'] = {'method': 'copy fixture to clean temp directory', 'clean_environment': True, 'artifact': self.artifact('install')}
            data['launch'] = {'action': 'python app.py', 'artifact': self.artifact('launch')}
            data['actions'] = [{'action': 'run fixture', 'artifact': self.artifact('journey')}]
        ref = self.write(f'.vibe-flow/evidence/{id_}.json', data)
        self.state['evidence'].append(ref)
        self.save()
        return ref

    def review(self, evidence, scope='task', **overrides):
        self.n += 1
        data = {'id': f'R{self.n}', 'session_id': f'independent-test-session-{self.n}', 'author_session_id': 'implementer-test-session',
                'scope': scope, 'timestamp': '2026-09-12T12:00:00Z', 'context': self.context(), 'inputs': [*self.state['contracts'].values(), *evidence],
                'completed': True, 'verdict': 'pass', 'findings': [], 'resolutions': []}
        if scope == 'task':
            data['task_id'] = 'T1'
        data.update(overrides)
        ref = self.write(f'.vibe-flow/reviews/{data["id"]}.json', data)
        self.state['reviews'].append(ref)
        self.save()
        return ref

    def advance(self, delivery=False):
        self.call('advance', '--delivery' if delivery else '--task', *([] if delivery else ['T1']), '--expect-revision', str(self.state['revision']), expected=0)
        self.state = self.read('.vibe-flow/state.json')

    def finish_task(self):
        ev = self.evidence()
        self.review([ev])
        self.advance()
        return ev

    def finish_delivery(self):
        ev = [self.evidence('final_check')]
        requirements = self.read(self.state['contracts']['requirements']['path'])
        ev += [self.evidence('host_run', h['id']) for h in requirements['hosts']]
        self.review(ev, scope='delivery')
        self.advance(delivery=True)

class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='vibe-test-')
        self.addCleanup(self.tmp.cleanup)
        self.p = Project(self.tmp.name)

    def next(self):
        _, data = self.p.call('status')
        return data.get('next_skill'), data

    def rejected(self, *args):
        code, data = self.p.call(*args)
        self.assertNotEqual(code, 0, data)
        return data

    def test_empty_routes_interview_without_writing(self):
        before = (self.p.root / '.vibe-flow/state.json').read_bytes()
        name, data = self.next()
        self.assertEqual(name, 'vibe-interview', data)
        self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())

    def test_full_non_git_project_can_deliver(self):
        self.p.setup()
        self.p.finish_task()
        self.p.finish_delivery()
        self.p.call('check', '--delivery', expected=0)
        name, data = self.next()
        self.assertIsNone(name, data)

    def test_missing_user_confirmation_blocks(self):
        self.p.setup()
        self.p.state['confirmations'] = []
        self.p.save()
        result = self.rejected('check', '--task', 'T1')
        self.assertIn('unregistered', str(result))

    def test_waiting_review_never_self_signs(self):
        self.p.setup()
        self.p.evidence()
        self.rejected('check', '--task', 'T1')
        self.assertEqual(self.next()[0], 'vibe-review')

    def test_self_review_and_incomplete_review_rejected(self):
        self.p.setup()
        ev = self.p.evidence()
        self.p.review([ev], session_id='implementer-test-session')
        self.rejected('check', '--task', 'T1')

    def test_incomplete_review_rejected(self):
        self.p.setup()
        ev = self.p.evidence()
        self.p.review([ev], completed=False)
        self.rejected('check', '--task', 'T1')

    def test_all_required_hosts_are_needed(self):
        self.p.setup(hosts=['windows', 'linux'])
        self.p.finish_task()
        ev = [self.p.evidence('final_check'), self.p.evidence('host_run', 'windows')]
        self.p.review(ev, scope='delivery')
        self.rejected('check', '--delivery')

    def test_build_and_task_pass_do_not_prove_installation(self):
        self.p.setup()
        self.p.finish_task()
        ev = self.p.evidence('final_check')
        self.p.review([ev], scope='delivery')
        self.rejected('check', '--delivery')

    def test_source_change_invalidates_delivery_preserves_history(self):
        self.p.setup()
        self.p.finish_task()
        self.p.finish_delivery()
        self.p.write('new-runtime-input.txt', 'new input')
        self.rejected('check', '--delivery')
        self.assertEqual(self.next()[0], 'vibe-verify')
        self.assertEqual(len(self.p.read('.vibe-flow/state.json')['task_passes']), 1)

    def test_state_artifacts_do_not_change_source_fingerprint(self):
        self.p.setup()
        before = self.p.context()['source']
        self.p.artifact('extra')
        self.p.save()
        self.assertEqual(before, self.p.context()['source'])
        self.p.write('untracked.py', 'x = 1')
        self.assertNotEqual(before, self.p.context()['source'])

    def test_changed_document_breaks_old_confirmation(self):
        self.p.setup()
        self.p.write('.vibe-flow/requirements.md', 'Different behavior requested')
        self.rejected('check', '--task', 'T1')

    def test_tampered_artifact_blocks(self):
        self.p.setup()
        ev = self.p.evidence()
        self.p.review([ev])
        doc = self.p.read(ev['path'])
        self.p.write(doc['acceptance'][0]['artifact']['path'], 'replaced')
        self.rejected('check', '--task', 'T1')

    def test_different_evidence_versions_cannot_combine(self):
        self.p.setup()
        self.p.finish_task()
        final = self.p.evidence('final_check')
        self.p.write('app.py', 'print("changed")')
        host = self.p.evidence('host_run')
        self.p.review([final, host], scope='delivery')
        self.rejected('check', '--delivery')

    def test_manually_written_pass_without_raw_evidence_fails(self):
        self.p.setup()
        self.p.state['task_passes'] = [{'task_id': 'T1', 'passed': True}]
        self.p.state['delivery'] = {'passed': True}
        self.p.save()
        self.rejected('check', '--delivery')

    def test_revision_conflict_does_not_mutate_state(self):
        self.p.setup()
        ev = self.p.evidence()
        self.p.review([ev])
        before = (self.p.root / '.vibe-flow/state.json').read_bytes()
        code, _ = self.p.call('advance', '--task', 'T1', '--expect-revision', '999')
        self.assertEqual(code, 4)
        self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())

    def test_path_escape_rejected(self):
        self.p.setup()
        self.p.state['contracts']['requirements']['path'] = '../requirements.json'
        self.p.save()
        self.rejected('check', '--task', 'T1')

    def test_blocker_requires_explicit_independent_resolution(self):
        self.p.setup()
        ev = self.p.evidence()
        finding = {'id': 'F1', 'severity': 'blocker', 'requirement': 'A1', 'evidence': [self.p.artifact('finding')],
                   'impact': 'Core behavior unavailable', 'fix': 'Repair behavior', 'retest': 'Run app.py', 'route': 'build'}
        first = self.p.review([ev], verdict='fail', findings=[finding])
        self.p.review([ev])
        self.rejected('check', '--task', 'T1')
        old_id = self.p.read(first['path'])['id']
        self.p.review([ev, first], resolutions=[{'review_id': old_id, 'finding_id': 'F1', 'decision': 'closed', 'reason': 'Verified behavior via new test evidence', 'evidence': [self.p.artifact('retest')]}])
        self.p.call('check', '--task', 'T1', expected=0)

    def test_active_operation_blocks_advance(self):
        self.p.setup()
        ev = self.p.evidence()
        self.p.review([ev])
        self.p.state['active_operations'] = [{'id': 'pending-install', 'description': 'Installation outcome requires inspection', 'kind': 'install', 'status': 'running'}]
        self.p.save()
        self.rejected('advance', '--task', 'T1', '--expect-revision', str(self.p.state['revision']))

    def test_corrupt_state_not_treated_as_new_project(self):
        self.p.write('.vibe-flow/state.json', '{invalid')
        code, out = self.p.call('status')
        self.assertEqual(code, 3, out)


    def test_plan_extension_keeps_original_task_history(self):
        self.p.setup()
        self.p.finish_task()
        old_ref = self.p.state['contracts']['plan']
        plan = self.p.read(old_ref['path'])
        plan['document'] = self.p.write('.vibe-flow/contracts/plan-v2.md', '# Extended plan\nT1 then T2')
        plan['tasks'].append({'id': 'T2', 'document': self.p.write('.vibe-flow/tasks/T2-v1.md', '# T2\nRun additional slice.'), 'depends_on': ['T1'], 'acceptance': ['A1'], 'outcome': 'An additional running slice', 'run': 'python app.py'})
        self.p.state['contracts']['plan'] = self.p.write('.vibe-flow/contracts/plan-v2.json', plan)
        self.p.save()
        name, data = self.next()
        self.assertEqual(name, 'vibe-build', data)
        self.assertEqual(data.get('task_id'), 'T2', data)

    def test_changed_task_cannot_reuse_historical_receipt(self):
        self.p.setup()
        self.p.finish_task()
        plan = self.p.read(self.p.state['contracts']['plan']['path'])
        plan['document'] = self.p.write('.vibe-flow/contracts/plan-v2.md', '# Changed task specification')
        plan['tasks'][0]['outcome'] = 'Now does more than before'
        self.p.state['contracts']['plan'] = self.p.write('.vibe-flow/contracts/plan-v2.json', plan)
        self.p.save()
        name, data = self.next()
        self.assertEqual(name, 'vibe-build', data)
        self.assertEqual(data.get('task_id'), 'T1', data)

    def test_internal_technical_notes_do_not_revoke_product_approval(self):
        self.p.setup()
        self.p.write('.vibe-flow/technical-notes.md', '# New internal design choice preserving product behavior')
        ev = self.p.evidence()
        self.p.review([ev])
        self.p.call('check', '--task', 'T1', expected=0)

    def test_empty_host_list_and_dependency_cycle_rejected(self):
        self.p.setup()
        plan = self.p.read(self.p.state['contracts']['plan']['path'])
        plan['tasks'][0]['depends_on'] = ['T2']
        plan['tasks'].append({'id': 'T2', 'document': self.p.write('.vibe-flow/tasks/T2-v1.md', '# T2'), 'depends_on': ['T1'], 'acceptance': ['A1']})
        self.p.state['contracts']['plan'] = self.p.write('.vibe-flow/contracts/plan-cycle.json', plan)
        self.p.save()
        self.rejected('check', '--task', 'T1')

    def test_nested_build_source_is_not_ignored(self):
        self.p.setup()
        before = self.p.context()['source']
        self.p.write('src/build/compiler.py', 'print("runtime code")')
        self.assertNotEqual(before, self.p.context()['source'])

    def test_duplicate_review_session_rejected(self):
        self.p.setup()
        ev = self.p.evidence()
        self.p.review([ev], session_id='one-reviewer')
        self.p.review([ev], session_id='one-reviewer')
        self.rejected('check', '--task', 'T1')

    def test_latest_failure_not_hidden_by_old_success(self):
        self.p.setup()
        ev = self.p.evidence()
        self.p.review([ev])
        failref = self.p.evidence()
        failed = self.p.read(failref['path'])
        failed['acceptance'][0]['result'] = 'fail'
        self.p.state['evidence'][-1] = self.p.write(failref['path'], failed)
        self.p.save()
        self.rejected('check', '--task', 'T1')


    def test_resolution_with_unbound_context_cannot_clear_blocker(self):
        self.p.setup()
        ev = self.p.evidence()
        finding = {'id': 'F1', 'severity': 'blocker', 'requirement': 'A1', 'evidence': [self.p.artifact('finding')],
                   'impact': 'Core behavior unavailable', 'fix': 'Repair behavior', 'retest': 'Run app.py', 'route': 'build'}
        first = self.p.review([ev], verdict='fail', findings=[finding])
        old = self.p.read(first['path'])['id']
        self.p.review([first], context={k: '0' * 64 for k in self.p.context()},
                      resolutions=[{'review_id': old, 'finding_id': 'F1', 'decision': 'closed', 'reason': 'Unbound claim', 'evidence': [self.p.artifact('claim')]}])
        self.rejected('check', '--task', 'T1')

    def test_implementation_session_cannot_review_delivery_using_other_operator(self):
        self.p.setup()
        self.p.finish_task()
        refs = [self.p.evidence('final_check'), self.p.evidence('host_run')]
        for ref in refs:
            item = self.p.read(ref['path'])
            item['session_id'] = 'different-operator'
            replacement = self.p.write(ref['path'], item)
            self.p.state['evidence'] = [replacement if x['path'] == ref['path'] else x for x in self.p.state['evidence']]
        self.p.save()
        refs = self.p.state['evidence'][-2:]
        self.p.review(refs, scope='delivery', session_id='implementer-test-session', author_session_id='different-operator')
        self.rejected('check', '--delivery')

    def test_root_build_runtime_files_change_fingerprint(self):
        self.p.setup()
        self.p.write('build/runtime.py', 'print("works")')
        before = self.p.context()['source']
        self.p.write('build/runtime.py', 'raise RuntimeError("broken")')
        self.assertNotEqual(before, self.p.context()['source'])

    def test_task_document_change_requires_task_reverification(self):
        self.p.setup()
        self.p.finish_task()
        plan = self.p.read(self.p.state['contracts']['plan']['path'])
        plan['document'] = self.p.write('.vibe-flow/contracts/plan-v2.md', '# Plan same order')
        plan['tasks'][0]['document'] = self.p.write('.vibe-flow/tasks/T1-v2.md', '# T1\nChanged task boundary.')
        self.p.state['contracts']['plan'] = self.p.write('.vibe-flow/contracts/plan-v2.json', plan)
        self.p.save()
        name, data = self.next()
        self.assertEqual(name, 'vibe-build', data)
        self.assertEqual(data['task_id'], 'T1', data)

    def test_dropping_blocker_index_does_not_clear_raw_report(self):
        self.p.setup()
        ev = self.p.evidence()
        finding = {'id': 'F1', 'severity': 'blocker', 'requirement': 'A1', 'evidence': [self.p.artifact('finding')],
                   'impact': 'Core behavior unavailable', 'fix': 'Repair behavior', 'retest': 'Run app.py', 'route': 'build'}
        first = self.p.review([ev], verdict='fail', findings=[finding])
        self.p.review([ev])
        self.p.state['reviews'] = [ref for ref in self.p.state['reviews'] if ref != first]
        self.p.save()
        result = self.rejected('check', '--task', 'T1')
        self.assertIn('unregistered', str(result))


    def test_resolution_cannot_select_old_success_over_new_failure(self):
        self.p.setup()
        ev = self.p.evidence()
        finding = {'id': 'F1', 'severity': 'blocker', 'requirement': 'A1', 'evidence': [self.p.artifact('finding')],
                   'impact': 'Behavior fails', 'fix': 'Fix behavior', 'retest': 'Run app', 'route': 'build'}
        first = self.p.review([ev], verdict='fail', findings=[finding])
        newer = self.p.evidence()
        bad = self.p.read(newer['path'])
        bad['acceptance'][0]['result'] = 'fail'
        self.p.state['evidence'][-1] = self.p.write(newer['path'], bad)
        self.p.save()
        old = self.p.read(first['path'])['id']
        self.p.review([ev, first], resolutions=[{'review_id': old, 'finding_id': 'F1', 'decision': 'closed', 'reason': 'Old success claim', 'evidence': [self.p.artifact('claim')]}])
        name, data = self.next()
        self.assertEqual(name, 'vibe-build', data)
        self.assertIn('blocker', str(data).lower())

    def test_dropped_failed_evidence_index_is_detected(self):
        self.p.setup()
        self.p.finish_task()
        self.p.finish_delivery()
        failed = self.p.evidence('final_check')
        data = self.p.read(failed['path'])
        data['acceptance'][0]['result'] = 'fail'
        self.p.write(failed['path'], data)
        self.p.state['evidence'].pop()
        self.p.save()
        result = self.rejected('check', '--delivery')
        self.assertIn('unregistered', str(result))

    def test_dropped_rejected_confirmation_index_is_detected(self):
        self.p.setup()
        self.p.write('.vibe-flow/confirmations/rejection.json', {'id': 'C-REJECT', 'contract': 'design',
            'contract_sha256': self.p.state['contracts']['design']['sha256'], 'actor': 'user', 'decision': 'rejected',
            'evidence': self.p.write('.vibe-flow/confirmations/rejection.txt', 'Synthetic rejection')})
        result = self.rejected('check', '--task', 'T1')
        self.assertIn('unregistered', str(result))

    def test_invalid_empty_historical_contract_cannot_close_delivery_blocker(self):
        self.p.setup()
        self.p.finish_task()
        final = self.p.evidence('final_check')
        host = self.p.evidence('host_run')
        finding = {'id': 'FD', 'severity': 'blocker', 'requirement': 'A1', 'evidence': [self.p.artifact('problem')],
                   'impact': 'Delivery broken', 'fix': 'Fix it', 'retest': 'Install and run', 'route': 'build'}
        first = self.p.review([final, host], scope='delivery', verdict='fail', findings=[finding])
        ctx = self.p.context()
        req = self.p.write('.vibe-flow/contracts/empty-req.json', {'document': self.p.artifact('reqdoc'), 'acceptance': [], 'hosts': [], 'source_excludes': []})
        des = self.p.write('.vibe-flow/contracts/empty-des.json', {'document': self.p.artifact('desdoc'), 'requirements_sha256': req['sha256']})
        plan = self.p.write('.vibe-flow/contracts/empty-plan.json', {'document': self.p.artifact('plandoc'), 'requirements_sha256': req['sha256'], 'design_sha256': des['sha256'], 'tasks': []})
        badctx = dict(ctx, requirements=req['sha256'], design=des['sha256'], plan=plan['sha256'])
        bad_ev = self.p.evidence('final_check', context=badctx)
        old = self.p.read(first['path'])['id']
        self.p.review([req, des, plan, first, bad_ev], scope='delivery', context=badctx, verdict='fail',
                      resolutions=[{'review_id': old, 'finding_id': 'FD', 'decision': 'closed', 'reason': 'Empty contract claim', 'evidence': [self.p.artifact('claim')]}])
        self.p.review([final, host], scope='delivery')
        self.rejected('check', '--delivery')

if __name__ == '__main__':
    unittest.main()
