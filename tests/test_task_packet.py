"""Task handoff regressions; synthetic confirmations are not product acceptance evidence."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from test_design_conformance import DesignProject
from test_workflow import SCRIPT

PACKET_SCRIPT = SCRIPT.with_name('task_packet.py')
sys.path.insert(0, str(SCRIPT.parent))
spec = importlib.util.spec_from_file_location('task_packet_tests', PACKET_SCRIPT)
packet_tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packet_tool)


class TaskPacketTests(unittest.TestCase):
    def project(self):
        tmp = tempfile.TemporaryDirectory(prefix='vibe-task-packet-')
        self.addCleanup(tmp.cleanup)
        self.p = DesignProject(tmp.name).setup()
        plan = self.p.read(self.p.state['contracts']['plan']['path'])
        for task in plan['tasks']:
            task.update(outcome='Observe fixture output', run='python app.py', execution={
                'scope': ['app.py'], 'prerequisites': [], 'checks': [{
                    'acceptance': task['acceptance'], 'action': 'python app.py',
                    'expected': 'vibe fixture', 'failure_signal': 'nonzero exit or incorrect output'}]})
        self.p.change_contract('plan', plan)
        return self.p

    def call(self, *args, expected=0):
        p = self.p
        before = (p.root / '.vibe-flow/state.json').read_bytes()
        result = subprocess.run([sys.executable, '-B', str(PACKET_SCRIPT), '--project', str(p.root), *args],
                                capture_output=True, text=True, encoding='utf-8')
        self.assertNotIn('Traceback', result.stderr)
        self.assertEqual(result.stderr, '')
        payload = json.loads(result.stdout)
        self.assertEqual(result.returncode, expected, payload)
        self.assertEqual(before, (p.root / '.vibe-flow/state.json').read_bytes())
        return payload

    def prepare(self, task='T1', name='T1-v1.json', expected=0):
        return self.call('prepare', '--task', task, '--output', '.vibe-flow/handoffs/' + name, expected=expected)

    def validate(self, name='T1-v1.json', expected=0):
        return self.call('validate', '--packet', '.vibe-flow/handoffs/' + name, expected=expected)

    def edit_task(self, fn):
        plan = self.p.read(self.p.state['contracts']['plan']['path'])
        fn(plan['tasks'][0])
        self.p.change_contract('plan', plan)

    def test_valid_packet_roundtrip_uses_original_references_without_state_mutation(self):
        p = self.project()
        secret = 'fixture-secret-not-for-packet-body'
        p.write('app.py', '# ' + secret + '\nprint("vibe fixture")\n')
        original = self.prepare()
        self.assertTrue(original['ok'])
        self.assertEqual(original['readiness'], 'file_level_only')
        self.assertEqual(self.validate()['packet'], original['packet'])
        document = p.read(original['packet']['path'])
        self.assertEqual(document['task_id'], 'T1')
        self.assertEqual(document['inputs']['applicable_rule_paths'], ['AGENTS.md'])
        self.assertEqual(document['inputs']['scope_source_files'], [p.ref('app.py')])
        self.assertEqual([item['id'] for item in document['inputs']['design_checks']], ['V1'])
        self.assertEqual([item['contract'] for item in document['inputs']['confirmations']], ['requirements', 'design'])
        self.assertNotIn(secret, json.dumps(document))
        self.assertEqual(document['requires_agent_verification'], original['requires_agent_verification'])
        p.call('check', '--task', 'T1', expected=2)  # A handoff never grants task approval.

    def test_missing_execution_result_entry_or_check_fields_route_to_plan(self):
        cases = [('execution', lambda t: t.pop('execution')),
                 ('outcome', lambda t: t.pop('outcome')),
                 ('run', lambda t: t.pop('run')),
                 ('scope', lambda t: t['execution'].pop('scope')),
                 ('prerequisites', lambda t: t['execution'].pop('prerequisites')),
                 ('checks', lambda t: t['execution'].pop('checks')),
                 ('failure_signal', lambda t: t['execution']['checks'][0].pop('failure_signal'))]
        for field, mutate in cases:
            with self.subTest(field=field):
                self.project()
                self.edit_task(mutate)
                result = self.prepare(expected=2)
                self.assertEqual(result['next_skill'], 'vibe-plan')
                self.assertIn(field, str(result['missing']))

    def test_checks_must_cover_every_task_acceptance(self):
        self.project()
        self.edit_task(lambda t: t.update(acceptance=['A1', 'A2']))
        result = self.prepare(expected=2)
        self.assertIn('do not cover task acceptance: A2', str(result))
        self.assertEqual(result['next_skill'], 'vibe-plan')

    def test_malformed_execution_values_fail_as_json(self):
        cases = [('scope', [], 'must not be empty'), ('scope', ['app.py', 'app.py'], 'duplicate'),
                 ('prerequisites', ['Python', 'Python'], 'duplicates'), ('prerequisites', [1], 'nonempty string'),
                 ('checks', [], 'must not be empty'), ('checks', [None], 'must be an object'),
                 ('checks', [{'acceptance': ['A9'], 'action': 'x', 'expected': 'x', 'failure_signal': 'x'}], 'unknown task acceptance'),
                 ('checks', [{'acceptance': ['A1', 'A1'], 'action': 'x', 'expected': 'x', 'failure_signal': 'x'}], 'duplicates'),
                 ('checks', [{'acceptance': ['A1'], 'action': '', 'expected': 'x', 'failure_signal': 'x'}], 'nonempty string')]
        for field, value, message in cases:
            with self.subTest(field=field, value=value):
                self.project()
                self.edit_task(lambda t: t['execution'].update({field: value}))
                result = self.prepare(expected=3)
                self.assertIn(message, result['message'])

    def test_dependency_requires_real_historical_pass_before_dispatch(self):
        p = self.project()
        plan = p.read(p.state['contracts']['plan']['path'])
        plan['tasks'][1]['depends_on'] = ['T1']
        p.change_contract('plan', plan)
        result = self.prepare('T2', expected=2)
        self.assertEqual(result['next_skill'], 'vibe-build')
        self.assertIn('dependency task has not passed: T1', str(result))
        p.finish_task()
        self.prepare('T2')

    def test_completed_task_is_not_redispatched(self):
        p = self.project()
        p.finish_task()
        result = self.prepare(expected=2)
        self.assertIn('already has a valid pass', str(result))

    def test_missing_root_rules_and_missing_design_checks_route_upstream(self):
        p = self.project()
        plan = p.read(p.state['contracts']['plan']['path'])
        plan.pop('project_rules')
        p.change_contract('plan', plan)
        self.assertEqual(self.prepare(expected=2)['next_skill'], 'vibe-plan')
        p = self.project()
        design = p.read(p.state['contracts']['design']['path'])
        design.pop('checks')
        p.change_contract('design', design)
        p.confirm('design')
        plan = p.read(p.state['contracts']['plan']['path'])
        plan['design_sha256'] = p.state['contracts']['design']['sha256']
        for task in plan['tasks']:
            task.pop('design_checks')
        p.change_contract('plan', plan)
        self.assertEqual(self.prepare(expected=2)['next_skill'], 'vibe-design')

    def test_nested_rules_are_required_and_emitted_for_owned_directories(self):
        p = self.project()
        p.write('src/nested/item.py', 'print(1)')
        p.write('src/AGENTS.md', '# Source rules')
        p.write('src/nested/AGENTS.md', '# Nested rules')
        p.write('other/AGENTS.md', '# Unrelated rules')
        self.edit_task(lambda t: t['execution'].update(scope=['src']))
        result = self.prepare(expected=2)
        self.assertIn('src/AGENTS.md', str(result))
        self.assertIn('src/nested/AGENTS.md', str(result))
        self.assertNotIn('other/AGENTS.md', str(result))
        plan = p.read(p.state['contracts']['plan']['path'])
        for path in ('src/AGENTS.md', 'src/nested/AGENTS.md'):
            plan['project_rules'].append({'path': path, 'snapshot': p.write('.vibe-flow/rules/' + path,
                (p.root / path).read_text(encoding='utf-8'))})
        p.change_contract('plan', plan)
        result = self.prepare()
        document = p.read(result['packet']['path'])
        self.assertEqual(document['inputs']['applicable_rule_paths'], ['AGENTS.md', 'src/AGENTS.md', 'src/nested/AGENTS.md'])

    def test_new_file_scope_inherits_existing_ancestor_rules(self):
        p = self.project()
        p.write('src/AGENTS.md', '# Source rules')
        self.edit_task(lambda t: t['execution'].update(scope=['src/new/sub/item.py']))
        result = self.prepare(expected=2)
        self.assertIn('src/AGENTS.md', str(result))

    def test_source_drift_including_outside_scope_invalidates_old_packet(self):
        for path in ('app.py', 'new-unrelated.py'):
            with self.subTest(path=path):
                p = self.project()
                original = self.prepare()
                packet_raw = (p.root / original['packet']['path']).read_bytes()
                p.write(path, 'print("changed")')
                result = self.validate(expected=2)
                self.assertIn('handoff is stale', str(result))
                self.assertEqual(packet_raw, (p.root / original['packet']['path']).read_bytes())
                self.prepare(name='T1-v2.json')

    def test_rules_and_original_contract_drift_block_resume(self):
        for mode in ('rules-change', 'rules-missing', 'contract-change', 'document-missing'):
            with self.subTest(mode=mode):
                p = self.project()
                self.prepare()
                if mode == 'rules-change':
                    p.write('AGENTS.md', '# Different rules')
                elif mode == 'rules-missing':
                    (p.root / 'AGENTS.md').unlink()
                elif mode == 'contract-change':
                    p.write(p.state['contracts']['plan']['path'], '{}')
                else:
                    (p.root / '.vibe-flow/tasks/T1.md').unlink()
                result = self.validate(expected=2)
                self.assertFalse(result['ok'])
                self.assertTrue(result['inspection_required'] or result['next_skill'] == 'vibe-plan')

    def test_new_plan_version_invalidates_old_packet(self):
        self.project()
        self.prepare()
        self.edit_task(lambda t: t.update(outcome='Revised actual outcome'))
        result = self.validate(expected=2)
        self.assertIn('handoff is stale', str(result))

    def test_packet_payload_tampering_never_grants_readiness(self):
        mutations = [('task', lambda d: d['task'].update(outcome='forged')),
                     ('inputs', lambda d: d['inputs'].update(project_rules=[])),
                     ('agent_checks', lambda d: d.update(requires_agent_verification=[])),
                     ('unknown_field', lambda d: d.update(approved=True)),
                     ('other_project', lambda d: d.update(project_root='another-project'))]
        for label, mutate in mutations:
            with self.subTest(label=label):
                p = self.project()
                result = self.prepare()
                document = p.read(result['packet']['path'])
                mutate(document)
                p.write(result['packet']['path'], document)
                self.validate(expected=3)

    def test_malformed_packets_return_json_errors_without_tracebacks(self):
        cases = [None, [], {}, {'schema_version': 1, 'kind': 'vibe-task-handoff'}]
        for document in cases:
            with self.subTest(document=document):
                p = self.project()
                p.write('.vibe-flow/handoffs/bad.json', document)
                self.validate('bad.json', expected=3)
        fields = {'created_at': {}, 'state_revision': True, 'context': [], 'task_id': [],
                  'task_spec': None, 'task': None, 'inputs': None}
        for field, value in fields.items():
            with self.subTest(field=field):
                p = self.project()
                result = self.prepare()
                document = p.read(result['packet']['path'])
                document[field] = value
                p.write(result['packet']['path'], document)
                self.validate(expected=3)

    def test_outputs_are_new_direct_handoff_json_files_without_traversal(self):
        p = self.project()
        result = self.prepare()
        raw = (p.root / result['packet']['path']).read_bytes()
        self.prepare(expected=3)
        self.assertEqual(raw, (p.root / result['packet']['path']).read_bytes())
        for path in ('../packet.json', 'AGENTS.md', '.vibe-flow/state.json',
                     '.vibe-flow/handoffs/sub/packet.json', '.vibe-flow/handoffs/packet.txt',
                     str(p.root / 'packet.json')):
            with self.subTest(path=path):
                self.call('prepare', '--task', 'T1', '--output', path, expected=3)
        self.assertFalse((p.root / 'packet.json').exists())
        self.validate('absent.json', expected=2)

    def test_unsafe_scopes_and_ancestors_of_immutable_inputs_are_rejected(self):
        for path in ('.', '..', '../app.py', '/app.py', 'C:/app.py', '*.py', 'src/./file.py',
                     '.vibe-flow', '.vibe-flow/state.json'):
            with self.subTest(path=path):
                self.project()
                self.edit_task(lambda t: t['execution'].update(scope=[path]))
                self.prepare(expected=3)
        p = self.project()
        plan = p.read(p.state['contracts']['plan']['path'])
        plan['tasks'][0]['document'] = p.write('docs/task-immutable.md', '# Retained task')
        plan['tasks'][0]['execution']['scope'] = ['docs']
        p.change_contract('plan', plan)
        result = self.prepare(expected=3)
        self.assertIn('retained workflow input', str(result))

    def test_unrelated_state_revision_does_not_stale_packet(self):
        p = self.project()
        original = self.prepare()
        p.state['revision'] += 1
        p.save()
        self.assertEqual(self.validate()['packet'], original['packet'])

    def start_operation(self):
        p = self.p
        operation = {'id': 'task-T1', 'description': 'Executor session owns T1; packet T1-v1.json'}
        manifest = '.vibe-flow/transactions/start-task.json'
        p.write(manifest, {'id': 'start-task', 'operations': {'start': [operation]}})
        p.call('register', '--manifest', manifest, '--expect-revision', str(p.state['revision']), expected=0)
        p.state = p.read('.vibe-flow/state.json')
        return operation

    def test_active_operations_allow_only_readonly_packet_validation(self):
        p = self.project()
        original = self.prepare()
        self.assertFalse(original['dispatch_ready'])
        self.assertEqual(original['active_operations'], [])
        packet_raw = (p.root / original['packet']['path']).read_bytes()
        operation = self.start_operation()
        before = (p.root / '.vibe-flow/state.json').read_bytes()
        result = self.prepare(name='T1-v2.json', expected=2)
        self.assertTrue(result['inspection_required'])
        self.assertIn('active operations', str(result))
        validated = self.validate()
        self.assertEqual(validated['packet'], original['packet'])
        self.assertEqual(validated['active_operations'], [operation])
        self.assertFalse(validated['dispatch_ready'])
        self.assertEqual(validated['readiness'], 'file_level_only')
        self.assertIn('owns its operation', str(validated['requires_agent_verification']))
        self.assertIn('does not authorize dispatch', str(validated['requires_agent_verification']))
        for args in [('status',), ('check', '--task', 'T1'),
                     ('advance', '--task', 'T1', '--expect-revision', str(p.state['revision']))]:
            _, out = p.call(*args, expected=2)
            self.assertIn('active operations', str(out))
        self.assertEqual(before, (p.root / '.vibe-flow/state.json').read_bytes())
        self.assertEqual(packet_raw, (p.root / original['packet']['path']).read_bytes())

    def test_active_operation_does_not_allow_stale_or_tampered_packet(self):
        for mode, expected in [('source', 2), ('tampered', 3), ('rules', 2)]:
            with self.subTest(mode=mode):
                p = self.project()
                original = self.prepare()
                operation = self.start_operation()
                if mode == 'source':
                    p.write('app.py', 'print("changed")')
                elif mode == 'rules':
                    p.write('AGENTS.md', '# Unrecorded rules')
                else:
                    document = p.read(original['packet']['path'])
                    document['inputs']['project_rules'] = []
                    p.write(original['packet']['path'], document)
                self.validate(expected=expected)
                self.assertEqual(p.read('.vibe-flow/state.json')['active_operations'], [operation])

    def test_readonly_validation_keeps_reroute_and_pending_review_guards(self):
        for mode in ('reroute', 'pending-review'):
            with self.subTest(mode=mode):
                p = self.project()
                self.prepare()
                operation = self.start_operation()
                if mode == 'reroute':
                    p.state['reroute'] = {'stage': 'design', 'reason': 'Product behavior changed',
                                          'evidence': p.artifact('reroute')}
                    p.save()
                else:
                    evidence = p.evidence()
                    raw = p.review([evidence], timestamp=None, completed=False, verdict='blocked')
                    p.state['reviews'].pop()
                    p.save()
                    manifest = '.vibe-flow/transactions/raw-attempt.json'
                    p.write(manifest, {'id': 'raw-attempt', 'review_attempts': [{'id': 'attempt-1',
                        'path': raw['path'], 'scope': 'task', 'task_id': 'T1',
                        'reason': 'Synthetic interrupted reviewer'}]})
                    p.call('register', '--manifest', manifest, '--expect-revision', str(p.state['revision']), expected=0)
                    p.state = p.read('.vibe-flow/state.json')
                result = self.validate(expected=2)
                self.assertEqual(result['next_skill'], 'vibe-design' if mode == 'reroute' else 'vibe-review')
                self.assertIn('explicit reroute' if mode == 'reroute' else 'unresolved raw review attempts', str(result))
                self.assertEqual(p.read('.vibe-flow/state.json')['active_operations'], [operation])

    def test_activity_change_during_readonly_validation_is_a_conflict(self):
        p = self.project()
        self.prepare()
        self.start_operation()
        original = packet_tool.stable_again
        def change_activity(current, expected, **options):
            p.state['active_operations'].append({'id': 'second-operation', 'description': 'Concurrent change'})
            p.save()
            original(current, expected, **options)
        with mock.patch.object(packet_tool, 'stable_again', side_effect=change_activity):
            with self.assertRaisesRegex(packet_tool.wf.Conflict, 'workflow state changed'):
                packet_tool.validate_packet(p.root, '.vibe-flow/handoffs/T1-v1.json')

    def test_source_or_state_race_prevents_publication_and_cleans_temporary(self):
        for mode in ('source', 'state'):
            with self.subTest(mode=mode):
                p = self.project()
                project, payload = packet_tool.inspect_readiness(p.root, 'T1')
                if mode == 'source':
                    p.write('app.py', 'print("concurrent")')
                else:
                    p.state['revision'] += 1
                    p.save()
                with self.assertRaises(packet_tool.wf.Conflict):
                    packet_tool.create_packet(project, payload, '.vibe-flow/handoffs/raced.json')
                self.assertEqual(list((p.root / '.vibe-flow/handoffs').iterdir()), [])

    def test_concurrent_destination_is_never_replaced(self):
        p = self.project()
        project, payload = packet_tool.inspect_readiness(p.root, 'T1')
        original = packet_tool.stable_again
        target = p.root / '.vibe-flow/handoffs/raced.json'
        def change_destination(current, expected):
            original(current, expected)
            target.write_text('other-writer', encoding='utf-8')
        with mock.patch.object(packet_tool, 'stable_again', side_effect=change_destination):
            with self.assertRaises(packet_tool.wf.Conflict):
                packet_tool.create_packet(project, payload, '.vibe-flow/handoffs/raced.json')
        self.assertEqual(target.read_text(encoding='utf-8'), 'other-writer')
        self.assertEqual(list(target.parent.iterdir()), [target])

    def test_packet_change_during_validation_is_detected(self):
        p = self.project()
        reference = self.prepare()['packet']
        original = packet_tool.stable_again
        def change_packet(current, expected, **options):
            original(current, expected, **options)
            p.write(reference['path'], '{}')
        with mock.patch.object(packet_tool, 'stable_again', side_effect=change_packet):
            with self.assertRaisesRegex(packet_tool.wf.Conflict, 'packet changed during validation'):
                packet_tool.validate_packet(p.root, reference['path'])

    def test_unknown_task_and_uninitialized_project_have_structured_failures(self):
        p = self.project()
        result = self.prepare('T404', expected=3)
        self.assertIn('unknown task id', str(result))
        (p.root / '.vibe-flow/state.json').unlink()
        with self.assertRaisesRegex(packet_tool.wf.Missing, 'no workflow state'):
            packet_tool.inspect_readiness(p.root, 'T1')


if __name__ == '__main__':
    unittest.main()
