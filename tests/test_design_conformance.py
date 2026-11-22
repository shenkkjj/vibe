"""Synthetic protocol regressions; no fixture is real UI validation or user approval."""
import copy
import importlib.util
import tempfile
import unittest

from test_workflow import Project, SCRIPT

spec = importlib.util.spec_from_file_location('design_conformance_guard', SCRIPT)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


class DesignProject(Project):
    def setup(self):
        req = self.contract('requirements', {
            'acceptance': [{'id': 'A1', 'required': True}, {'id': 'A2', 'required': True}],
            'hosts': [{'id': 'web', 'acceptance': ['A1']}, {'id': 'service', 'acceptance': ['A2']}],
            'source_excludes': []})
        self.confirm('requirements')
        self.baseline = self.write('.vibe-flow/design/baseline.txt', 'Synthetic selected UI and behavior baseline.')
        des = self.contract('design', {'requirements_sha256': req['sha256'], 'attachments': [self.baseline],
            'checks': [{'id': 'V1', 'acceptance': ['A1'], 'kind': 'visual', 'reference': self.baseline},
                       {'id': 'B1', 'acceptance': ['A2'], 'kind': 'behavior', 'reference': self.baseline}]})
        self.confirm('design')
        self.write('AGENTS.md', '# Project rules\nPreserve approved design.\n')
        rules = self.write('.vibe-flow/rules/AGENTS-v1.md', (self.root / 'AGENTS.md').read_text(encoding='utf-8'))
        self.contract('plan', {'requirements_sha256': req['sha256'], 'design_sha256': des['sha256'],
            'project_rules': [{'path': 'AGENTS.md', 'snapshot': rules}],
            'tasks': [{'id': task, 'document': self.write('.vibe-flow/tasks/' + task + '.md', '# ' + task),
                       'depends_on': [], 'acceptance': [acceptance], 'design_checks': [check]}
                      for task, acceptance, check in [('T1', 'A1', 'V1'), ('T2', 'A2', 'B1')]]})
        return self

    def replace_evidence(self, ref, data):
        replacement = self.write(ref['path'], data)
        self.state['evidence'][-1] = replacement
        self.save()
        return replacement

    def evidence(self, kind='self_check', host='web', context=None, task='T1', checks=None):
        ref = super().evidence(kind, host, context)
        data = self.read(ref['path'])
        if kind == 'self_check':
            data['task_id'] = task
        ids = ['A1', 'A2'] if kind == 'final_check' else ['A1' if (task == 'T1' if kind == 'self_check' else host == 'web') else 'A2']
        data['acceptance'] = [dict(data['acceptance'][0], id=ident) for ident in ids]
        if checks is None:
            checks = ['V1' if ident == 'A1' else 'B1' for ident in ids]
        data['design_checks'] = [{'id': ident, 'result': 'pass', 'command': 'compare synthetic captured output',
            'expected': 'selected baseline', 'actual': 'synthetic matching capture', 'reference': self.baseline,
            'artifact': self.artifact('comparison'), 'observed': [self.artifact('observed')]}
            for ident in checks]
        return self.replace_evidence(ref, data)

    def finish_tasks(self):
        for task in ('T1', 'T2'):
            evidence = self.evidence(task=task)
            self.review([evidence], task_id=task)
            self.call('advance', '--task', task, '--expect-revision', str(self.state['revision']), expected=0)
            self.state = self.read('.vibe-flow/state.json')

    def change_contract(self, name, obj):
        self.n += 1
        self.state['contracts'][name] = self.write('.vibe-flow/contracts/' + name + '-change-' + str(self.n) + '.json', obj)
        self.save()

    def finish_delivery(self):
        evidence = [self.evidence('final_check'), self.evidence('host_run', 'web'), self.evidence('host_run', 'service')]
        self.review(evidence, scope='delivery')
        self.advance(delivery=True)
        return evidence


class DesignConformanceTests(unittest.TestCase):
    def project(self):
        tmp = tempfile.TemporaryDirectory(prefix='vibe-design-conformance-')
        self.addCleanup(tmp.cleanup)
        self.p = DesignProject(tmp.name).setup()
        return self.p

    def blocked(self, message, delivery=False, expected=2):
        p = self.p
        before = (p.root / '.vibe-flow/state.json').read_bytes()
        args = ['--delivery'] if delivery else ['--task', 'T1']
        _, result = p.call('check', *args, expected=expected)
        self.assertIn(message, str(result))
        p.call('advance', *args, '--expect-revision', str(p.state['revision']), expected=expected)
        self.assertEqual(before, (p.root / '.vibe-flow/state.json').read_bytes())
        return result

    def test_functional_pass_and_review_cannot_replace_visual_evidence(self):
        p = self.project()
        evidence = p.evidence(checks=[])
        p.review([evidence])
        self.blocked('design checks not passed: V1')
        _, status = p.call('status', expected=2)
        self.assertEqual(status['next_skill'], 'vibe-build')

    def test_task_final_and_host_use_their_own_design_scopes(self):
        p = self.project()
        p.finish_tasks()
        p.finish_delivery()
        _, status = p.call('status', expected=0)
        self.assertIsNone(status['next_skill'])

    def test_latest_missing_failed_blocked_or_wrong_reference_cannot_reuse_earlier_pass(self):
        for mode in ('missing', 'fail', 'blocked', 'wrong-reference', 'unknown', 'out-of-scope'):
            with self.subTest(mode=mode):
                p = self.project()
                first = p.evidence()
                p.review([first])
                latest = p.evidence(checks=[] if mode == 'missing' else None)
                data = p.read(latest['path'])
                message = 'design checks not passed: V1'
                if mode in ('fail', 'blocked'):
                    data['design_checks'][0]['result'] = mode
                elif mode == 'wrong-reference':
                    data['design_checks'][0]['reference'] = p.artifact('unapproved-direction')
                    message = 'baseline does not match'
                elif mode in ('unknown', 'out-of-scope'):
                    data['design_checks'][0]['id'] = 'V9' if mode == 'unknown' else 'B1'
                    message = 'unknown or out-of-scope'
                latest = p.replace_evidence(latest, data)
                p.review([latest])
                self.blocked(message)

    def test_final_and_host_cannot_skip_design_checks(self):
        for kind in ('final_check', 'host_run'):
            with self.subTest(kind=kind):
                p = self.project()
                p.finish_tasks()
                evidence = [p.evidence('final_check', checks=['V1'] if kind == 'final_check' else None),
                            p.evidence('host_run', 'web', checks=[] if kind == 'host_run' else None),
                            p.evidence('host_run', 'service')]
                p.review(evidence, scope='delivery')
                self.blocked(kind + ' design checks not passed', delivery=True)
                _, status = p.call('status', expected=2)
                self.assertEqual(status['next_skill'], 'vibe-verify')

    def test_plan_missing_or_uncovered_design_mapping_routes_plan(self):
        for mode in ('missing', 'uncovered'):
            with self.subTest(mode=mode):
                p = self.project()
                plan = p.read(p.state['contracts']['plan']['path'])
                if mode == 'missing':
                    plan['tasks'][0].pop('design_checks')
                else:
                    plan['tasks'][0]['design_checks'] = []
                p.change_contract('plan', plan)
                result = self.blocked('map design_checks' if mode == 'missing' else 'does not cover design checks')
                self.assertEqual(result['next_skill'], 'vibe-plan')

    def test_invalid_task_design_mappings_rejected(self):
        for ids, message in [(['V9'], 'unknown design'), (['V1', 'V1'], 'duplicate design'),
                             (['B1'], 'does not intersect'), ([{}], 'ids must be strings'),
                             (None, 'must be an array')]:
            with self.subTest(ids=ids):
                p = self.project()
                plan = p.read(p.state['contracts']['plan']['path'])
                plan['tasks'][0]['design_checks'] = ids
                p.change_contract('plan', plan)
                self.blocked(message, expected=3)

    def test_invalid_design_check_definition_rejected(self):
        cases = [('checks', [], 'must not be empty'), ('checks', None, 'must be an array'),
                 ('acceptance', [], 'must cover'), ('acceptance', ['A9'], 'unknown acceptance'),
                 ('acceptance', [{}], 'must be strings'), ('kind', 'image', 'visual or behavior'),
                 ('reference', None, 'must be an object')]
        for field, value, message in cases:
            with self.subTest(field=field, value=value):
                p = self.project()
                design = p.read(p.state['contracts']['design']['path'])
                if field == 'checks':
                    design['checks'] = value
                else:
                    design['checks'][0][field] = value
                p.change_contract('design', design)
                self.blocked(message, expected=3)
        p = self.project()
        design = p.read(p.state['contracts']['design']['path'])
        design['checks'][0]['reference'] = p.artifact('not-attached')
        p.change_contract('design', design)
        self.blocked('design document or an attachment', expected=3)

    def test_malformed_comparison_evidence_never_crashes_or_passes(self):
        cases = [('result', 'yes', 'pass/fail/blocked'), ('observed', [], 'must contain'),
                 ('observed', None, 'must be an array'), ('reference', None, 'must be an object'),
                 ('artifact', None, 'must be an object'), ('actual', '', 'nonempty string')]
        for field, value, message in cases:
            with self.subTest(field=field):
                p = self.project()
                evidence = p.evidence()
                data = p.read(evidence['path'])
                data['design_checks'][0][field] = value
                p.replace_evidence(evidence, data)
                self.blocked(message, expected=3)
        for value in (None, {}, [{'id': 'V1'}, {'id': 'V1'}]):
            p = self.project()
            evidence = p.evidence()
            data = p.read(evidence['path'])
            data['design_checks'] = value
            p.replace_evidence(evidence, data)
            self.blocked('design_checks', expected=3)

    def test_missing_or_drifted_live_rules_block_even_an_already_delivered_project(self):
        for mode in ('missing', 'drifted', 'empty'):
            with self.subTest(mode=mode):
                p = self.project()
                p.finish_tasks()
                p.finish_delivery()
                if mode == 'missing':
                    (p.root / 'AGENTS.md').unlink()
                else:
                    p.write('AGENTS.md', '' if mode == 'empty' else '# Unrecorded rules')
                result = self.blocked('project rule missing or changed: AGENTS.md', delivery=True)
                self.assertEqual(result['next_skill'], 'vibe-plan')
                _, status = p.call('status', expected=2)
                self.assertEqual(status['next_skill'], 'vibe-plan')

    def test_invalid_rule_snapshot_or_path_rejected(self):
        cases = [('empty-list', 'must not be empty'), ('same-file', 'must differ'),
                 ('control-path', 'mutable workflow control'), ('empty-snapshot', 'must not be empty'),
                 ('duplicate', 'duplicate project rule'), ('bad-text', 'UTF-8')]
        for mode, message in cases:
            with self.subTest(mode=mode):
                p = self.project()
                plan = p.read(p.state['contracts']['plan']['path'])
                if mode == 'empty-list':
                    plan['project_rules'] = []
                elif mode == 'same-file':
                    plan['project_rules'][0]['snapshot'] = p.ref('AGENTS.md')
                elif mode == 'control-path':
                    plan['project_rules'][0]['path'] = '.vibe-flow/state.json'
                elif mode == 'duplicate':
                    plan['project_rules'].append(copy.deepcopy(plan['project_rules'][0]))
                else:
                    path = '.vibe-flow/rules/bad.md'
                    (p.root / path).write_bytes(b'\xff' if mode == 'bad-text' else b'  \n')
                    plan['project_rules'][0]['snapshot'] = p.ref(path)
                p.change_contract('plan', plan)
                self.blocked(message, expected=3)

    def test_new_rule_version_preserves_history_without_checking_old_live_bytes(self):
        p = self.project()
        p.finish_tasks()
        p.finish_delivery()
        old_plan_ref = p.state['contracts']['plan']
        old_plan = p.read(old_plan_ref['path'])
        old_snapshot = old_plan['project_rules'][0]['snapshot']
        old_raw = (p.root / old_snapshot['path']).read_bytes()
        p.write('AGENTS.md', '# Revised project rules\nPreserve selected design and navigation.\n')
        plan = copy.deepcopy(old_plan)
        plan['project_rules'][0]['snapshot'] = p.write('.vibe-flow/rules/AGENTS-v2.md', (p.root / 'AGENTS.md').read_text(encoding='utf-8'))
        planref = p.write('.vibe-flow/contracts/plan-v2.json', plan)
        manifest = '.vibe-flow/transactions/rules-v2.json'
        p.write(manifest, {'id': 'rules-v2', 'contracts': {'plan': planref['path']}})
        p.call('register', '--manifest', manifest, '--expect-revision', str(p.state['revision']), expected=0)
        p.state = p.read('.vibe-flow/state.json')
        loaded = guard.Project(p.root)
        loaded.load()
        self.assertTrue(loaded.historical_pass('T1'))
        self.assertTrue(loaded.historical_pass('T2'))
        self.assertIn(old_plan_ref, p.state['contract_history'])
        self.assertEqual(old_raw, (p.root / old_snapshot['path']).read_bytes())
        self.blocked('missing current final_check evidence', delivery=True)
        p.finish_delivery()
        p.call('status', expected=0)

    def test_incomplete_visual_retest_does_not_close_a_finding(self):
        p = self.project()
        evidence = p.evidence()
        finding = {'id': 'F-UI', 'severity': 'blocker', 'requirement': 'V1',
                   'evidence': [p.artifact('mismatch')], 'impact': 'Approved UI changed',
                   'fix': 'Restore selected baseline', 'retest': 'Capture and compare UI', 'route': 'build'}
        first = p.review([evidence], verdict='fail', findings=[finding])
        missing = p.evidence(checks=[])
        resolution = {'review_id': p.read(first['path'])['id'], 'finding_id': 'F-UI', 'decision': 'closed',
                      'reason': 'Claimed resolved', 'evidence': [p.artifact('claim')]}
        p.review([missing, first], resolutions=[resolution])
        loaded = guard.Project(p.root)
        loaded.load()
        self.assertTrue(loaded.open_findings())
        valid = p.evidence()
        p.review([valid, first], resolutions=[resolution])
        p.advance()
        loaded = guard.Project(p.root)
        loaded.load()
        self.assertEqual(loaded.open_findings(), {})

    def test_historical_resolution_uses_original_design_mapping(self):
        p = self.project()
        evidence = p.evidence()
        finding = {'id': 'F-UI', 'severity': 'blocker', 'requirement': 'V1',
                   'evidence': [p.artifact('mismatch')], 'impact': 'UI changed',
                   'fix': 'Restore UI', 'retest': 'Compare capture', 'route': 'build'}
        first = p.review([evidence], verdict='fail', findings=[finding])
        p.review([evidence, first], resolutions=[{'review_id': p.read(first['path'])['id'],
            'finding_id': 'F-UI', 'decision': 'closed', 'reason': 'Matching captured output',
            'evidence': [p.artifact('retest')]}])
        p.advance()
        design = p.read(p.state['contracts']['design']['path'])
        new_baseline = p.write('.vibe-flow/design/baseline-v2.txt', 'Synthetic new direction, no actual user confirmation.')
        design['attachments'] = [new_baseline]
        for check in design['checks']:
            check['reference'] = new_baseline
            check['id'] += '-NEW'
        desref = p.write('.vibe-flow/contracts/design-v2.json', design)
        plan = p.read(p.state['contracts']['plan']['path'])
        plan['design_sha256'] = desref['sha256']
        for task in plan['tasks']:
            task['design_checks'] = [ident + '-NEW' for ident in task['design_checks']]
        planref = p.write('.vibe-flow/contracts/plan-v2.json', plan)
        manifest = '.vibe-flow/transactions/design-v2.json'
        p.write(manifest, {'id': 'design-v2', 'contracts': {'design': desref['path'], 'plan': planref['path']}})
        p.call('register', '--manifest', manifest, '--expect-revision', str(p.state['revision']), expected=0)
        p.state = p.read('.vibe-flow/state.json')
        loaded = guard.Project(p.root)
        loaded.load()
        self.assertEqual(loaded.open_findings(), {})
        self.assertFalse(loaded.historical_pass('T1'))

    def test_design_baseline_cannot_be_reused_as_observed_output(self):
        for baseline in ('attachment', 'document'):
            with self.subTest(baseline=baseline):
                p = self.project()
                evidence = p.evidence()
                data = p.read(evidence['path'])
                design = p.read(p.state['contracts']['design']['path'])
                data['design_checks'][0]['observed'] = [p.baseline if baseline == 'attachment' else design['document']]
                evidence = p.replace_evidence(evidence, data)
                p.review([evidence])
                self.blocked('observed output reuses a design baseline')

    def test_critical_live_rules_cannot_be_excluded_from_source_evidence(self):
        p = self.project()
        requirements = p.read(p.state['contracts']['requirements']['path'])
        requirements['source_excludes'] = ['AGENTS.md']
        p.change_contract('requirements', requirements)
        p.confirm('requirements')
        design = p.read(p.state['contracts']['design']['path'])
        design['requirements_sha256'] = p.state['contracts']['requirements']['sha256']
        p.change_contract('design', design)
        p.confirm('design')
        plan = p.read(p.state['contracts']['plan']['path'])
        plan.update(requirements_sha256=p.state['contracts']['requirements']['sha256'],
                    design_sha256=p.state['contracts']['design']['sha256'])
        p.change_contract('plan', plan)
        result = self.blocked('project rule is excluded from the source snapshot: AGENTS.md')
        self.assertEqual(result['next_skill'], 'vibe-plan')
        self.assertEqual(p.read(p.state['contracts']['requirements']['path'])['source_excludes'], ['AGENTS.md'])

    def test_attempt_disposition_requires_current_design_comparison(self):
        p = self.project()
        evidence = p.evidence()
        raw = p.review([evidence], timestamp=None, completed=False, verdict='blocked')
        p.state['reviews'].pop()
        p.save()
        manifest = '.vibe-flow/transactions/raw-attempt.json'
        p.write(manifest, {'id': 'raw-attempt', 'review_attempts': [{'id': 'attempt-1', 'path': raw['path'],
            'scope': 'task', 'task_id': 'T1', 'reason': 'Synthetic incomplete report'}]})
        p.call('register', '--manifest', manifest, '--expect-revision', str(p.state['revision']), expected=0)
        p.state = p.read('.vibe-flow/state.json')
        missing = p.evidence(checks=[])
        report = p.review([missing, raw], attempt_resolutions=[{'attempt_id': 'attempt-1',
            'reason': 'Claimed complete retest', 'evidence': [p.artifact('retest')]}])
        p.state['reviews'].pop()
        p.save()
        manifest = '.vibe-flow/transactions/disposition-missing-design.json'
        p.write(manifest, {'id': 'disposition-missing-design', 'reviews': [report['path']],
            'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': p.read(report['path'])['id']}]})
        _, result = p.call('register', '--manifest', manifest, '--expect-revision', str(p.state['revision']), expected=2)
        self.assertIn('design checks not passed: V1', str(result))
        p.state = p.read('.vibe-flow/state.json')
        self.assertFalse(p.state.get('attempt_dispositions'))
        valid = p.evidence()
        current = p.review([valid, raw], attempt_resolutions=[{'attempt_id': 'attempt-1',
            'reason': 'Complete synthetic comparison retained', 'evidence': [p.artifact('retest-valid')]}])
        p.state['reviews'].pop()
        p.save()
        manifest = '.vibe-flow/transactions/disposition-complete.json'
        p.write(manifest, {'id': 'disposition-complete', 'reviews': [report['path'], current['path']],
            'attempt_dispositions': [{'attempt_id': 'attempt-1', 'review_id': p.read(current['path'])['id']}]})
        p.call('register', '--manifest', manifest, '--expect-revision', str(p.state['revision']), expected=0)
        p.state = p.read('.vibe-flow/state.json')
        p.advance()

    def test_rules_and_comparison_files_keep_immutable_archive_roles(self):
        p = self.project()
        evidence = p.evidence()
        loaded = guard.Project(p.root)
        loaded.load()
        protected = loaded.protected_archive_paths()
        plan = p.read(p.state['contracts']['plan']['path'])
        comparison = p.read(evidence['path'])['design_checks'][0]
        refs = [plan['project_rules'][0]['snapshot'], comparison['reference'], comparison['artifact'], *comparison['observed']]
        for ref in refs:
            self.assertIn(loaded.path(ref['path']), protected)
        # A retained snapshot outside the workflow directory must also remain immutable.
        snapshot = p.write('retained-rule-copy.md', '# Saved rules')
        plan['project_rules'][0]['snapshot'] = snapshot
        p.change_contract('plan', plan)
        loaded = guard.Project(p.root)
        loaded.load()
        with self.assertRaisesRegex(guard.Invalid, 'immutable workflow role'):
            loaded.archive_source_allowed(loaded.path(snapshot['path']), loaded.protected_archive_paths())


if __name__ == '__main__':
    unittest.main()
