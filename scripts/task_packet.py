#!/usr/bin/env python3
"""Prepare immutable task handoffs; file readiness only, never task approval or execution."""
import argparse
import copy
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import sys
import tempfile

if __name__ == '__main__':
    sys.dont_write_bytecode = True  # a CLI run must not leave __pycache__ in the installed skill
import workflow as wf

VERSION = 1
AGENT_CHECKS = [
    'Read the original project rules, task, confirmed contracts and design references; a packet is only an index.',
    'Verify every execution prerequisite in the real environment; strings are not proof that conditions hold.',
    'Judge whether scope, checks, expected results and failure signals are adequate for this task and its risks.',
    'Verify tools, permissions, resource ownership and isolation before execution; scope grants no authorization.',
    'Keep the approved design and existing behavior; self-check and a fresh independent review are still required.'
]


def required(value, label):
    if value is None:
        raise wf.Missing(label + ' is missing; complete the task execution contract', 'plan')
    return value


def scope_paths(project, values):
    values = wf.array(required(values, 'execution.scope'), 'execution.scope')
    wf.need(bool(values), 'execution.scope must not be empty')
    paths, seen = [], set()
    protected = project.protected_archive_paths()
    for value in values:
        wf.text(value, 'execution.scope entry')
        normalized = value.replace('\\', '/')
        parts = normalized.split('/')
        wf.need(not any(c in normalized for c in '*?[]') and '.' not in parts,
                'execution.scope must be concrete relative paths, not roots or globs')
        wf.need(not PurePosixPath(normalized).is_absolute() and not PureWindowsPath(normalized).drive,
                'execution.scope must be project-relative')
        path = project.path(normalized)
        relative = path.relative_to(project.root).as_posix()
        wf.need('.vibe-flow' not in PurePosixPath(relative).parts,
                'execution.scope cannot include workflow control or evidence files')
        wf.need(not any(item == path or item.is_relative_to(path) for item in protected),
                'execution.scope cannot modify a retained workflow input or its containing directory: ' + value)
        identity = os.path.normcase(str(path))
        wf.need(identity not in seen, 'execution.scope contains duplicate paths')
        seen.add(identity)
        paths.append(path)
    return paths


def execution_spec(project, task):
    for name in ('outcome', 'run'):
        wf.text(required(task.get(name), 'task.' + name), 'task.' + name)
    spec = wf.mapping(required(task.get('execution'), 'task.execution'), 'task.execution')
    scopes = scope_paths(project, spec.get('scope'))
    prerequisites = wf.array(required(spec.get('prerequisites'), 'execution.prerequisites'), 'execution.prerequisites')
    for condition in prerequisites:
        wf.text(condition, 'execution prerequisite')
    wf.need(len(prerequisites) == len(set(prerequisites)), 'execution.prerequisites contains duplicates')
    checks = wf.array(required(spec.get('checks'), 'execution.checks'), 'execution.checks')
    wf.need(bool(checks), 'execution.checks must not be empty')
    covered = set()
    for check in checks:
        wf.mapping(check, 'execution check')
        ids = wf.array(required(check.get('acceptance'), 'execution check.acceptance'), 'execution check.acceptance')
        wf.need(bool(ids) and all(isinstance(x, str) for x in ids), 'execution check acceptance must contain task acceptance IDs')
        wf.need(len(ids) == len(set(ids)), 'execution check acceptance contains duplicates')
        wf.need(set(ids).issubset(task['acceptance']), 'execution check contains unknown task acceptance')
        covered.update(ids)
        for name in ('action', 'expected', 'failure_signal'):
            wf.text(required(check.get(name), 'execution check.' + name), 'execution check.' + name)
    if covered != set(task['acceptance']):
        raise wf.Missing('execution.checks do not cover task acceptance: ' + ', '.join(sorted(set(task['acceptance']) - covered)), 'plan')
    return scopes


def applicable_rules(project, scopes, rules):
    """Discover ancestor rules plus rules inside owned directory trees, without following links."""
    bound = {project.path(item['path']) for item in rules}
    if not rules or not any(path.parent == project.root for path in bound):
        raise wf.Missing('bind root AGENTS.md or an existing root equivalent in plan.project_rules', 'plan')
    found = set()
    for scope in scopes:
        base = scope if scope.is_dir() else scope.parent
        for directory in [base, *base.parents]:
            if not directory.is_relative_to(project.root):
                break
            rule = directory / 'AGENTS.md'
            if rule.exists():
                found.add(rule.resolve())
        if scope.is_dir():
            for base, dirs, names in os.walk(scope, followlinks=False):
                dirs[:] = sorted(name for name in dirs if name not in wf.DEFAULT_EXCLUDES
                                 and not (Path(base) / name).is_symlink()
                                 and not getattr(Path(base) / name, 'is_junction', lambda: False)())
                if 'AGENTS.md' in names:
                    found.add((Path(base) / 'AGENTS.md').resolve())
    wf.need(all(path.is_relative_to(project.root) for path in found), 'applicable AGENTS.md escapes project root')
    missing = sorted(path.relative_to(project.root).as_posix() for path in found - bound)
    if missing:
        raise wf.Missing('applicable project rules are not bound in plan.project_rules: ' + ', '.join(missing), 'plan')
    return sorted(path.relative_to(project.root).as_posix() for path in found | {p for p in bound if p.parent == project.root})


def readiness(root, task_id, read_only_validation=False):
    project = wf.Project(root)
    if not project.load():
        raise wf.Missing('project has no workflow state', 'requirements')
    # A launched executor must verify its existing packet while its operation is tracked.
    # Only this read-only check omits the activity stop; all other guards still run.
    # Restore the in-memory state even on failure; persistent state is never changed.
    original_state = project.state
    try:
        if read_only_validation:
            project.state = dict(original_state, active_operations=[])
        project.guard()
    finally:
        project.state = original_state
    tasks = project.tasks()
    wf.need(task_id in tasks, 'unknown task id ' + task_id)
    if project.historical_pass(task_id):
        raise wf.Missing('task already has a valid pass; do not redispatch completed work: ' + task_id, 'build')
    task = tasks[task_id]
    for dependency in task['depends_on']:
        if not project.historical_pass(dependency):
            raise wf.Missing('dependency task has not passed: ' + dependency, 'build')
    if 'checks' not in project.contract('design'):
        raise wf.Missing('design.checks is missing; bind the approved behavior or visual baseline before dispatch', 'design')
    scopes = execution_spec(project, task)
    rules = project.project_rules(project.contract('plan'))
    applicable = applicable_rules(project, scopes, rules)
    contracts = []
    for name in ('requirements', 'design', 'plan'):
        obj = project.contract(name)
        contracts.append({'name': name, 'reference': project.state['contracts'][name],
                          'document': obj['document'], 'attachments': obj.get('attachments', [])})
    confirmations = []
    for name in ('requirements', 'design'):
        matches = [(ref, obj) for ref, obj in project.records['confirmations']
                   if obj['contract'] == name and obj['contract_sha256'] == project.current()[name]]
        ref, obj = matches[-1]
        confirmations.append({'contract': name, 'record': ref, 'evidence': obj['evidence']})
    findings = project.open_findings()
    unresolved = []
    for ref, review in project.records['reviews']:
        if review['scope'] == 'task' and review.get('task_id') != task_id:
            continue
        ids = sorted(ident for review_id, ident in findings if review_id == review['id'])
        if ids:
            unresolved.append({'review': ref, 'finding_ids': ids})
    files = [ref for ref in project.source()['files']
             if any(project.path(ref['path']) == scope or project.path(ref['path']).is_relative_to(scope)
                    for scope in scopes)]
    result = {'schema_version': VERSION, 'kind': 'vibe-task-handoff', 'project_root': str(project.root),
              'task_id': task_id, 'context': project.current(), 'task_spec': wf.digest(task), 'task': copy.deepcopy(task),
              'inputs': {'contracts': contracts, 'task_document': task['document'], 'confirmations': confirmations,
                         'design_checks': [item for item in project.contract('design')['checks'] if item['id'] in task.get('design_checks', [])],
                         'project_rules': rules, 'applicable_rule_paths': applicable,
                         'scope_source_files': files, 'unresolved_findings': unresolved},
              'requires_agent_verification': AGENT_CHECKS}
    return project, result


def inspect_readiness(root, task_id, read_only_validation=False):
    try:
        return readiness(root, task_id, read_only_validation=read_only_validation)
    except wf.Invalid as exc:
        if ': missing file ' in str(exc) or ': SHA-256 mismatch for ' in str(exc):
            raise wf.Missing('original input is missing or changed: ' + str(exc), 'inspect') from exc
        raise


def handoff_path(project, relative):
    path = project.path(relative)
    folder = project.root / '.vibe-flow' / 'handoffs'
    wf.need(folder.resolve() == folder and path.parent == folder and path.suffix == '.json',
            'packet must be a JSON file directly inside .vibe-flow/handoffs')
    return path


def stable_again(project, expected, read_only_validation=False):
    try:
        fresh, current = inspect_readiness(project.root, expected['task_id'],
                                           read_only_validation=read_only_validation)
        if fresh.state_raw != project.state_raw or current != expected:
            raise wf.Conflict('project inputs or workflow state changed while preparing the packet')
    except (wf.Invalid, wf.Missing, OSError) as exc:
        raise wf.Conflict('project inputs changed while preparing the packet: ' + str(exc)) from exc


def create_packet(project, payload, relative):
    output = handoff_path(project, relative)
    wf.need(not output.exists(), 'packet output already exists; use a new handoff name')
    output.parent.mkdir(parents=True, exist_ok=True)
    packet = dict(payload, created_at=wf.now(), state_revision=project.state['revision'])
    raw = (json.dumps(packet, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode('utf-8')
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='wb', dir=output.parent, prefix='.handoff-', suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        stable_again(project, payload)
        # Hard-link publication is atomic and exclusive: the destination never exposes partial JSON.
        os.link(temporary, output)
    except FileExistsError as exc:
        raise wf.Conflict('packet output appeared concurrently; existing packet was not replaced') from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return {'path': output.relative_to(project.root).as_posix(), 'sha256': wf.sha(raw)}


def validate_packet(root, relative):
    project = wf.Project(root)
    path = handoff_path(project, relative)
    if not path.is_file():
        raise wf.Missing('handoff packet is missing: ' + relative, 'build')
    raw = path.read_bytes()
    packet = wf.parse_json(raw, 'handoff packet')
    wf.need(type(packet.get('schema_version')) is int and packet['schema_version'] == VERSION
            and packet.get('kind') == 'vibe-task-handoff', 'unsupported handoff packet format')
    wf.need(packet.get('project_root') == str(project.root), 'handoff packet belongs to a different project')
    wf.timestamp(packet.get('created_at'), 'packet.created_at')
    wf.need(type(packet.get('state_revision')) is int and packet['state_revision'] >= 0, 'packet.state_revision must be a nonnegative integer')
    wf.context(packet.get('context'), 'packet.context')
    wf.text(packet.get('task_id'), 'packet.task_id')
    wf.hash_value(packet.get('task_spec'), 'packet.task_spec')
    wf.need(wf.digest(wf.mapping(packet.get('task'), 'packet.task')) == packet['task_spec'], 'handoff task or task_spec was altered')
    current_project, current = inspect_readiness(root, packet['task_id'], read_only_validation=True)
    if current['context'] != packet['context']:
        raise wf.Missing('handoff is stale; prepare a new packet from current project inputs before dispatch or resume', 'build')
    comparable = {key: value for key, value in packet.items() if key not in ('created_at', 'state_revision')}
    wf.need(comparable == current, 'handoff payload does not match original inputs; do not trust edited packets')
    stable_again(current_project, current, read_only_validation=True)
    if path.read_bytes() != raw:
        raise wf.Conflict('handoff packet changed during validation')
    return {'path': relative, 'sha256': wf.sha(raw)}, current, copy.deepcopy(current_project.state['active_operations'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', default='.')
    commands = parser.add_subparsers(dest='command', required=True)
    prepare = commands.add_parser('prepare')
    prepare.add_argument('--task', required=True)
    prepare.add_argument('--output', required=True)
    validate = commands.add_parser('validate')
    validate.add_argument('--packet', required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'prepare':
            project, payload = inspect_readiness(args.project, args.task)
            reference = create_packet(project, payload, args.output)
            active = []
        else:
            reference, payload, active = validate_packet(args.project, args.packet)
        checks = list(AGENT_CHECKS)
        if active:
            checks.append('Active operations remain recorded. Verify this executor owns its operation, '
                          'its scope and resources are isolated, and no conflicting operation is running. '
                          'This read-only file validation does not authorize dispatch, resume or task approval.')
        output = {'ok': True, 'readiness': 'file_level_only', 'dispatch_ready': False,
                  'task_id': payload['task_id'], 'packet': reference, 'active_operations': active,
                  'requires_agent_verification': checks}
        code = 0
    except wf.Missing as exc:
        output = {'ok': False, 'error': 'not_ready', 'missing': exc.messages,
                  'next_skill': wf.ROUTES.get(exc.route, 'vibe-review' if exc.route == 'review' else None),
                  'inspection_required': exc.route == 'inspect'}
        code = 2
    except wf.Conflict as exc:
        output = {'ok': False, 'error': 'concurrent_change', 'message': str(exc), 'inspection_required': True}
        code = 4
    except (wf.Invalid, OSError, RecursionError) as exc:
        output = {'ok': False, 'error': 'invalid_packet_or_protocol', 'message': str(exc), 'inspection_required': True}
        code = 3
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return code


if __name__ == '__main__':
    wf.utf8_stdio()
    sys.exit(main())
