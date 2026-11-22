"""Synthetic host-mapping regressions; these records are not product acceptance."""
import copy
import importlib.util
import tempfile
import unittest

from test_workflow import Project, SCRIPT

spec = importlib.util.spec_from_file_location('host_acceptance_guard', SCRIPT)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


class HostProject(Project):
    def setup(self, hosts):
        req = self.contract('requirements', {
            'acceptance': [{'id': 'A1', 'required': True}, {'id': 'A2', 'required': True},
                           {'id': 'A3', 'required': False}],
            'hosts': hosts, 'source_excludes': []})
        self.confirm('requirements')
        des = self.contract('design', {'requirements_sha256': req['sha256']})
        self.confirm('design')
        self.contract('plan', {'requirements_sha256': req['sha256'], 'design_sha256': des['sha256'],
            'tasks': [{'id': 'T1', 'document': self.write('.vibe-flow/tasks/T1-v1.md', '# T1\nRun both acceptance paths.'),
                       'depends_on': [], 'acceptance': ['A1', 'A2']}]})
        return self

    def evidence(self, kind='self_check', host='local', context=None, ids=('A1', 'A2'), result='pass'):
        ref = super().evidence(kind, host, context)
        data = self.read(ref['path'])
        row = data['acceptance'][0]
        data['acceptance'] = [dict(row, id=ident, result=result) for ident in ids]
        ref = self.write(ref['path'], data)
        self.state['evidence'][-1] = ref
        self.save()
        return ref


class HostAcceptanceTests(unittest.TestCase):
    def project(self, hosts=None):
        tmp = tempfile.TemporaryDirectory(prefix='vibe-host-acceptance-')
        self.addCleanup(tmp.cleanup)
        if hosts is None:
            hosts = [{'id': 'web', 'acceptance': ['A1']}, {'id': 'server', 'acceptance': ['A2']}]
        self.p = HostProject(tmp.name).setup(copy.deepcopy(hosts))
        return self.p

    def blocked_delivery(self, message, expected=2):
        before = (self.p.root / '.vibe-flow/state.json').read_bytes()
        _, result = self.p.call('check', '--delivery', expected=expected)
        self.assertIn(message, str(result))
        self.p.call('advance', '--delivery', '--expect-revision', str(self.p.state['revision']), expected=expected)
        self.assertEqual(before, (self.p.root / '.vibe-flow/state.json').read_bytes())

    def test_omitted_mapping_keeps_all_required_per_host(self):
        p = self.project([{'id': 'web'}, {'id': 'server'}])
        p.finish_task()
        final = p.evidence('final_check')
        web = p.evidence('host_run', 'web', ids=['A1'])
        server = p.evidence('host_run', 'server')
        p.review([final, web, server], scope='delivery')
        self.blocked_delivery('host_run acceptance not passed: A2')
        web = p.evidence('host_run', 'web')
        p.review([final, web, server], scope='delivery')
        p.advance(delivery=True)
        p.call('status', expected=0)

    def test_distinct_host_acceptance_can_advance_delivery(self):
        p = self.project()
        p.finish_task()
        evidence = [p.evidence('final_check'), p.evidence('host_run', 'web', ids=['A1']),
                    p.evidence('host_run', 'server', ids=['A2'])]
        p.review(evidence, scope='delivery')
        p.advance(delivery=True)
        _, status = p.call('status', expected=0)
        self.assertIsNone(status['next_skill'])
        self.assertEqual(p.state['delivery']['evidence'], evidence)
        self.assertEqual(p.state['schema_version'], 1)

    def test_mixed_implicit_and_explicit_mapping_keeps_implicit_coverage(self):
        p = self.project([{'id': 'web', 'acceptance': ['A1']}, {'id': 'server'}])
        p.finish_task()
        evidence = [p.evidence('final_check'), p.evidence('host_run', 'web', ids=['A1']),
                    p.evidence('host_run', 'server')]
        p.review(evidence, scope='delivery')
        p.advance(delivery=True)
        p.call('check', '--delivery', expected=0)

    def test_host_evidence_cannot_be_missing_swapped_partial_or_latest_failed(self):
        cases = [('missing', 'missing current host_run evidence for server'),
                 ('wrong-host', 'missing current host_run evidence for server'),
                 ('partial', 'host_run acceptance not passed: A2'),
                 ('fail', 'host_run acceptance not passed: A2'),
                 ('blocked', 'host_run acceptance not passed: A2')]
        for mode, message in cases:
            with self.subTest(mode=mode):
                p = self.project()
                p.finish_task()
                evidence = [p.evidence('final_check'), p.evidence('host_run', 'web', ids=['A1'])]
                if mode == 'wrong-host':
                    evidence.append(p.evidence('host_run', 'other-server', ids=['A2']))
                elif mode == 'partial':
                    evidence.append(p.evidence('host_run', 'server', ids=['A1']))
                elif mode in ('fail', 'blocked'):
                    evidence.append(p.evidence('host_run', 'server', ids=['A2']))
                    evidence.append(p.evidence('host_run', 'server', ids=['A2'], result=mode))
                p.review(evidence, scope='delivery')
                self.blocked_delivery(message)

    def test_mapping_does_not_replace_installation_launch_or_user_journey(self):
        for field in ('installation', 'launch', 'actions', 'clean_environment'):
            with self.subTest(field=field):
                p = self.project()
                p.finish_task()
                final = p.evidence('final_check')
                web = p.evidence('host_run', 'web', ids=['A1'])
                server = p.evidence('host_run', 'server', ids=['A2'])
                data = p.read(server['path'])
                if field == 'clean_environment':
                    data['installation']['clean_environment'] = False
                else:
                    data.pop(field)
                server = p.write(server['path'], data)
                p.state['evidence'][-1] = server
                p.save()
                p.review([final, web, server], scope='delivery')
                message = 'clean installation' if field == 'clean_environment' else 'host_run.' + field
                self.blocked_delivery(message, expected=2 if field == 'clean_environment' else 3)

    def test_final_check_and_task_plan_still_cover_all_required(self):
        p = self.project()
        p.finish_task()
        evidence = [p.evidence('final_check', ids=['A1']), p.evidence('host_run', 'web', ids=['A1']),
                    p.evidence('host_run', 'server', ids=['A2'])]
        p.review(evidence, scope='delivery')
        self.blocked_delivery('final_check acceptance not passed: A2')
        p = self.project()
        plan = p.read(p.state['contracts']['plan']['path'])
        plan['tasks'][0]['acceptance'] = ['A1']
        p.state['contracts']['plan'] = p.write('.vibe-flow/plan-missing-A2.json', plan)
        p.save()
        _, result = p.call('check', '--task', 'T1', expected=2)
        self.assertIn('plan does not cover required acceptance: A2', str(result))

    def test_invalid_mappings_are_rejected(self):
        cases = [(['A9'], 'unknown acceptance'), (['A1', 'A1'], 'duplicate acceptance'),
                 ([], 'must cover acceptance'), (None, 'must be an array'),
                 ('A1', 'must be an array'), ([1], 'ids must be strings'),
                 ([{}], 'ids must be strings'), (['A3'], 'only required'),
                 (['A1'], 'hosts do not cover required acceptance: A2')]
        for acceptance, message in cases:
            with self.subTest(acceptance=acceptance):
                p = self.project([{'id': 'web', 'acceptance': acceptance}])
                _, result = p.call('check', '--delivery', expected=3)
                self.assertIn(message, str(result))
                self.assertIsNone(p.read('.vibe-flow/state.json')['delivery'])

    def test_required_security_item_cannot_be_left_out_of_host_union(self):
        p = self.project()
        req = p.read(p.state['contracts']['requirements']['path'])
        req['acceptance'].append({'id': 'SEC-AUTH-01', 'required': True})
        p.state['contracts']['requirements'] = p.write('.vibe-flow/requirements-security.json', req)
        p.save()
        self.blocked_delivery('hosts do not cover required acceptance: SEC-AUTH-01', expected=3)

    def test_mapping_change_invalidates_delivery_but_preserves_historical_resolution(self):
        p = self.project()
        p.finish_task()
        evidence = [p.evidence('final_check'), p.evidence('host_run', 'web', ids=['A1']),
                    p.evidence('host_run', 'server', ids=['A2'])]
        finding = {'id': 'F-HOST', 'severity': 'blocker', 'requirement': 'A2',
                   'evidence': [p.artifact('problem')], 'impact': 'Server path failed',
                   'fix': 'Repair server path', 'retest': 'Install and run server path', 'route': 'verify'}
        first = p.review(evidence, scope='delivery', verdict='fail', findings=[finding])
        resolved = p.review([*evidence, first], scope='delivery', resolutions=[{
            'review_id': p.read(first['path'])['id'], 'finding_id': 'F-HOST', 'decision': 'closed',
            'reason': 'Rechecked both hosts against their declared acceptance', 'evidence': [p.artifact('retest')]}])
        p.advance(delivery=True)
        originals = [*p.state['contracts'].values(), first, resolved, *evidence]
        old_bytes = {ref['path']: (p.root / ref['path']).read_bytes() for ref in originals}
        old_context = p.context()
        req = p.read(p.state['contracts']['requirements']['path'])
        req['hosts'] = [{'id': 'web', 'acceptance': ['A2']}, {'id': 'server', 'acceptance': ['A1']}]
        reqref = p.write('.vibe-flow/requirements-v2.json', req)
        des = p.read(p.state['contracts']['design']['path'])
        des['requirements_sha256'] = reqref['sha256']
        desref = p.write('.vibe-flow/design-v2.json', des)
        plan = p.read(p.state['contracts']['plan']['path'])
        plan.update(requirements_sha256=reqref['sha256'], design_sha256=desref['sha256'])
        planref = p.write('.vibe-flow/plan-v2.json', plan)
        manifest = '.vibe-flow/transactions/host-mapping-v2.json'
        p.write(manifest, {'id': 'host-mapping-v2', 'contracts': {
            'requirements': reqref['path'], 'design': desref['path'], 'plan': planref['path']}})
        p.call('register', '--manifest', manifest, '--expect-revision', str(p.state['revision']), expected=0)
        p.state = p.read('.vibe-flow/state.json')
        p.call('check', '--delivery', expected=2)
        _, impact = p.call('impact', expected=0)
        self.assertFalse(impact['confirmations_current']['requirements'])
        self.assertFalse(impact['tasks'][0]['historical_pass_valid'])
        self.assertFalse(impact['delivery']['current_pass_valid'])
        self.assertNotEqual(old_context['requirements'], impact['context']['requirements'])
        loaded = guard.Project(p.root)
        loaded.load()
        self.assertEqual(loaded.open_findings(), {})
        p.confirm('requirements')
        p.confirm('design')
        p.finish_task()
        self.blocked_delivery('missing current final_check evidence')
        current = [p.evidence('final_check'), p.evidence('host_run', 'web', ids=['A2']),
                   p.evidence('host_run', 'server', ids=['A1'])]
        p.review(current, scope='delivery')
        p.advance(delivery=True)
        p.call('status', expected=0)
        for path, raw in old_bytes.items():
            self.assertEqual(raw, (p.root / path).read_bytes())


if __name__ == '__main__':
    unittest.main()
