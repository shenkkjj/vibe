#!/usr/bin/env python3
"""File-based Vibe gates. Python standard library only; never runs project commands."""
import argparse
import copy
from contextlib import contextmanager
import datetime as dt
import fnmatch
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import sys
import tempfile

VERSION = 1
DEFAULT_EXCLUDES = ('.git', '.vibe-flow', 'node_modules', '__pycache__', '.pytest_cache',
                    '.mypy_cache', '.ruff_cache', '.cache', '.next', '.nuxt', '.venv',
                    'venv')
ROUTES = {'requirements': 'vibe-interview', 'design': 'vibe-design',
          'plan': 'vibe-plan', 'build': 'vibe-build', 'verify': 'vibe-verify'}
ROOT_EXCLUDES = ()
CONTEXT_KEYS = ('source', 'requirements', 'design', 'plan')

class Invalid(Exception):
    pass

class Conflict(Exception):
    pass

class Missing(Exception):
    def __init__(self, messages, route=None):
        self.messages = messages if isinstance(messages, list) else [messages]
        self.route = route
        super().__init__('; '.join(self.messages))

def need(condition, message):
    if not condition:
        raise Invalid(message)

def text(value, label):
    need(isinstance(value, str) and bool(value.strip()), label + ' must be a nonempty string')
    need(not value.startswith('REPLACE_WITH_'), label + ' is an unreplaced template placeholder')
    return value

def array(value, label):
    need(isinstance(value, list), label + ' must be an array')
    return value

def mapping(value, label):
    need(isinstance(value, dict), label + ' must be an object')
    return value

def sha(data):
    return hashlib.sha256(data).hexdigest()

def digest(value):
    return sha(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8'))

def hash_value(value, label):
    need(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value) is not None,
         label + ' must be a lowercase SHA-256 digest')
    return value

def parse_json(raw, label):
    def unique_keys(pairs):
        obj = {}
        for key, value in pairs:
            need(key not in obj, label + ': duplicate JSON key ' + key)
            obj[key] = value
        return obj
    try:
        return mapping(json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique_keys), label)
    except (ValueError, UnicodeError) as exc:
        raise Invalid(label + ': invalid UTF-8 JSON: ' + str(exc)) from exc

def unique_ids(rows, label):
    result = {}
    for row in array(rows, label):
        mapping(row, label + ' entry')
        ident = text(row.get('id'), label + ' id')
        need(ident not in result, label + ': duplicate id ' + ident)
        result[ident] = row
    return result

def context(value, label):
    mapping(value, label)
    for key in CONTEXT_KEYS:
        hash_value(value.get(key), label + '.' + key)
    return {key: value[key] for key in CONTEXT_KEYS}

def timestamp(value, label):
    text(value, label)
    try:
        parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
        need(parsed.utcoffset() is not None, label + ' must include timezone')
    except ValueError as exc:
        raise Invalid(label + ' must be an ISO-8601 timestamp') from exc

def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()

def utf8_stdio():
    """Print UTF-8 on every console: a GBK code page cannot encode every character."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='backslashreplace')

class Project:
    def __init__(self, root):
        self.root = Path(root).resolve()
        need(self.root.is_dir(), 'project root must exist and be a directory')
        self.state_path = self.path('.vibe-flow/state.json')
        self.state = None
        self.state_raw = None
        self.contracts = {}
        self.records = {}
        self.review_ids = {}
        self.valid_resolutions = set()
        self.source_cache = None
        self.current_context = None
        self.diagnostics = []
        self.attempts = {}
        self.disposed_attempts = set()
        self.archived_review_inputs = {}

    def path(self, relative):
        text(relative, 'relative path')
        normalized = relative.replace('\\', '/')
        pure = PurePosixPath(normalized)
        need(not pure.is_absolute() and not PureWindowsPath(normalized).drive
             and '..' not in pure.parts and '\x00' not in normalized,
             'path must remain relative to project root: ' + relative)
        resolved = (self.root / normalized).resolve()
        need(resolved != self.root and resolved.is_relative_to(self.root),
             'path escapes or equals project root: ' + relative)
        return resolved

    def persistent_path(self, relative):
        # Check the user-supplied lexical route before resolving links.  Otherwise
        # .vibe-flow/working/alias -> src/file could disguise mutable scratch data
        # as a permanent evidence reference.
        normalized = relative.replace('\\', '/')
        lexical = PurePosixPath(normalized)
        if lexical.parts[:2] == ('.vibe-flow', 'working'):
            raise Invalid('mutable workflow control file cannot be a persistent ref; save an immutable copy: ' + relative)
        path = self.path(relative)
        control_dir = self.state_path.parent
        controls = [self.state_path, control_dir / 'state.lock']
        controls.extend(control_dir.glob('state-*.tmp'))
        reserved = path in controls or (path.parent == control_dir and path.name.startswith('state-') and path.suffix == '.tmp')
        if path.exists() and not reserved:
            for item in controls:
                try:
                    if path.samefile(item):
                        reserved = True
                        break
                except FileNotFoundError:
                    # Another writer may have finished and removed its lock or temporary file.
                    continue
        working = control_dir / 'working'
        reserved = reserved or path.is_relative_to(working)
        # A hard-link outside the working directory must not turn mutable drafts into evidence.
        if path.is_file() and not reserved and path.stat().st_nlink > 1 and working.is_dir():
            for base, dirs, names in os.walk(working, followlinks=False):
                dirs[:] = [name for name in dirs if not (Path(base) / name).is_symlink()
                           and not getattr(Path(base) / name, 'is_junction', lambda: False)()]
                for name in names:
                    item = Path(base) / name
                    try:
                        if path.samefile(item):
                            reserved = True
                            break
                    except FileNotFoundError:
                        continue
                if reserved:
                    break
        need(not reserved, 'mutable workflow control file cannot be a persistent ref; save an immutable copy: ' + relative)
        return path

    def read_ref(self, reference, label='ref', as_json=True):
        mapping(reference, label)
        path = self.persistent_path(reference.get('path'))
        expected = hash_value(reference.get('sha256'), label + '.sha256')
        need(path.is_file(), label + ': missing file ' + str(reference['path']))
        raw = path.read_bytes()
        need(sha(raw) == expected, label + ': SHA-256 mismatch for ' + reference['path'])
        return parse_json(raw, reference['path']) if as_json else raw

    def ref_key(self, reference):
        return (str(self.path(reference['path'])), reference['sha256'])

    def refs(self, references, label, as_json=True):
        result, seen = [], set()
        for reference in array(references, label):
            obj = self.read_ref(reference, label, as_json=as_json)
            key = self.ref_key(reference)
            need(key[0] not in seen, label + ': duplicate file reference ' + reference['path'])
            seen.add(key[0])
            result.append((reference, obj))
        return result

    @contextmanager
    def inspect(self, label):
        try:
            yield
        except (Invalid, Missing, OSError, RecursionError, KeyError, TypeError) as exc:
            self.diagnostics.append({'kind': 'gate_not_met' if isinstance(exc, Missing) else 'invalid_protocol',
                                     'where': label, 'message': str(exc),
                                     'route': getattr(exc, 'route', 'inspect')})

    def require_readable(self, allow_unregistered=False):
        errors = [x for x in self.diagnostics if not (allow_unregistered and x['where'] == 'unregistered')]
        if errors:
            if any(x['kind'] == 'invalid_protocol' for x in errors):
                raise Invalid('; '.join(x['message'] for x in errors))
            raise Missing([x['message'] for x in errors], 'inspect')

    def load(self, recovery=False, state=None):
        if state is None:
            if not self.state_path.exists():
                return False
            self.state_raw = self.state_path.read_bytes()
            self.state = parse_json(self.state_raw, '.vibe-flow/state.json')
        else:
            self.state = state
        s = self.state
        need(type(s.get('schema_version')) is int and s['schema_version'] == VERSION,
             'unsupported or missing state schema_version')
        need(type(s.get('revision')) is int and s['revision'] >= 0, 'revision must be a nonnegative integer')
        mapping(s.get('contracts'), 'contracts')
        need(set(s['contracts']).issubset({'requirements', 'design', 'plan'}), 'unknown contract name')
        for key in ('confirmations', 'evidence', 'reviews', 'task_passes', 'active_operations'):
            array(s.get(key), key)
        for key in ('review_attempts', 'attempt_dispositions', 'transactions', 'contract_history', 'operation_history', 'reroute_history', 'source_archives'):
            array(s.get(key, []), key)
        need(s.get('delivery') is None or isinstance(s['delivery'], dict), 'delivery must be null or an object')
        with self.inspect('reroute'):
            reroute = s.get('reroute')
            if reroute is not None:
                mapping(reroute, 'reroute')
                need(reroute.get('stage') in ROUTES, 'reroute.stage is invalid')
                text(reroute.get('reason'), 'reroute.reason')
                self.read_ref(reroute.get('evidence'), 'reroute.evidence', as_json=False)
        with self.inspect('active_operations'):
            for item in s['active_operations']:
                mapping(item, 'active operation')
                text(item.get('id'), 'active operation id')
                text(item.get('description'), 'active operation description')
            unique_ids(s['active_operations'], 'active_operations')
        for key in ('confirmations', 'evidence', 'reviews'):
            self.records[key] = []
            paths, ids = set(), set()
            for reference in s[key]:
                with self.inspect(key):
                    obj = self.read_ref(reference, key)
                    path = self.path(reference['path'])
                    need(path.parent == self.path('.vibe-flow/' + key) and path.suffix == '.json',
                         key + ' records must be JSON files directly inside .vibe-flow/' + key)
                    ident = text(obj.get('id'), key + ' id')
                    need(path not in paths and ident not in ids, key + ': duplicate id or file')
                    paths.add(path)
                    ids.add(ident)
                    self.records[key].append((reference, obj))
        self.validate_source_archives()
        self.validate_confirmations()
        self.validate_evidence()
        self.validate_attempt_producers()
        self.validate_reviews()
        self.validate_attempts()
        self.validate_history()
        for kind in ('reviews', 'evidence', 'confirmations'):
            with self.inspect('unregistered'):
                registered = {self.path(ref['path']) for ref in s[kind]}
                if kind == 'reviews':
                    registered.update(self.path(x['raw']['path']) for x in s.get('review_attempts', []))
                record_dir = self.path('.vibe-flow/' + kind)
                if record_dir.exists():
                    unregistered = set(record_dir.glob('*.json')) - registered
                    if unregistered:
                        raise Missing('unregistered raw ' + kind + ' records; inspect and register without discarding: ' +
                                      ', '.join(sorted(p.name for p in unregistered)), 'inspect')
        if not recovery:
            self.require_readable()
        return True

    def validate_history(self):
        with self.inspect('history'):
            for reference in self.state.get('contract_history', []):
                obj = self.read_ref(reference, 'historical contract')
                self.read_ref(obj.get('document'), 'historical contract document', as_json=False)
                self.refs(obj.get('attachments', []), 'historical contract attachments', as_json=False)
                self.project_rules(obj)
                for task in obj.get('tasks', []):
                    self.read_ref(task.get('document'), 'historical task document', as_json=False)
            unique_ids(self.state.get('transactions', []), 'transactions')
            for item in self.state.get('transactions', []):
                self.read_ref(item.get('manifest'), 'transaction manifest', as_json=False)
                for reference in array(item.get('files'), 'transaction.files'):
                    self.read_ref(reference, 'transaction file', as_json=False)
            for key in ('operation_history', 'reroute_history'):
                for item in self.state.get(key, []):
                    mapping(item, key)
                    timestamp(item.get('recorded_at'), key + '.recorded_at')
                    if item.get('evidence'):
                        self.read_ref(item['evidence'], key + '.evidence', as_json=False)

    def protected_archive_paths(self):
        """Actual immutable workflow uses, irrespective of their directory names."""
        paths, contracts = set(), set()
        def add(reference):
            mapping(reference, 'immutable workflow ref')
            paths.add(self.persistent_path(reference.get('path')))
        def contract(reference):
            add(reference)
            key = self.ref_key(reference)
            if key in contracts:
                return
            contracts.add(key)
            obj = self.read_ref(reference, 'archive exclusion contract')
            add(obj.get('document'))
            for ref in array(obj.get('attachments', []), 'contract.attachments'):
                add(ref)
            for rule in array(obj.get('project_rules', []), 'contract.project_rules'):
                add(mapping(rule, 'project rule').get('snapshot'))
            for task in array(obj.get('tasks', []), 'contract.tasks'):
                add(mapping(task, 'contract task').get('document'))
        for reference in [*self.state['contracts'].values(), *self.state.get('contract_history', [])]:
            contract(reference)
        for kind in ('confirmations', 'evidence', 'reviews'):
            for reference in self.state[kind]:
                add(reference)
        for _, obj in self.records['confirmations']:
            add(obj.get('evidence'))
        for _, obj in self.records['evidence']:
            for item in array(obj.get('acceptance'), 'evidence.acceptance'):
                add(mapping(item, 'evidence acceptance').get('artifact'))
            for item in array(obj.get('design_checks', []), 'evidence.design_checks'):
                item = mapping(item, 'evidence design check')
                add(item.get('reference'))
                add(item.get('artifact'))
                for ref in array(item.get('observed'), 'design check.observed'):
                    add(ref)
            for ref in array(obj.get('artifacts', []), 'evidence.artifacts'):
                add(ref)
            if obj.get('kind') == 'host_run':
                install = mapping(obj.get('installation'), 'host_run.installation')
                add(install.get('artifact'))
                if 'package' in install:
                    add(install['package'])
                add(mapping(obj.get('launch'), 'host_run.launch').get('artifact'))
                for item in array(obj.get('actions'), 'host_run.actions'):
                    add(mapping(item, 'host action').get('artifact'))
        for _, obj in self.records['reviews']:
            # Ordinary source inputs remain archivable. Contract inputs have an explicit role.
            candidate = context(obj.get('context'), 'review.context')
            bound = {candidate[name] for name in ('requirements', 'design', 'plan')}
            for ref in array(obj.get('inputs'), 'review.inputs'):
                if mapping(ref, 'review input').get('sha256') in bound:
                    contract(ref)
            for key in ('findings', 'resolutions', 'attempt_resolutions'):
                for item in array(obj.get(key, []), 'review.' + key):
                    for ref in array(mapping(item, 'review ' + key + ' entry').get('evidence'), 'review ' + key + '.evidence'):
                        add(ref)
        for item in self.state.get('transactions', []):
            mapping(item, 'transaction')
            add(item.get('manifest'))
            for ref in array(item.get('files'), 'transaction.files'):
                add(ref)
        for key in ('operation_history', 'reroute_history'):
            for item in self.state.get(key, []):
                mapping(item, key + ' entry')
                if item.get('evidence'):
                    add(item['evidence'])
        if self.state.get('reroute'):
            add(mapping(self.state['reroute'], 'reroute').get('evidence'))
        for item in self.state.get('review_attempts', []):
            add(mapping(item, 'review attempt').get('raw'))
        return paths

    def archive_source_allowed(self, path, protected):
        need(not path.is_relative_to(self.path('.vibe-flow')), 'only candidate source files can be archived')
        forbidden = path in protected
        if path.exists() and not forbidden:
            for other in protected:
                try:
                    if path.samefile(other):
                        forbidden = True
                        break
                except FileNotFoundError:
                    continue
        need(not forbidden, 'file has an immutable workflow role and cannot be source-archived: ' + str(path.relative_to(self.root)))

    def validate_source_archives(self):
        registered = {self.ref_key(ref) for ref, _ in self.records['reviews']}
        seen = set()
        for record in self.state.get('source_archives', []):
            with self.inspect('source_archives'):
                protected = self.protected_archive_paths()
                report = self.read_ref(record.get('review'), 'source archive review')
                review_key = self.ref_key(record['review'])
                need(review_key in registered, 'source archive review must be registered')
                need(record.get('context') == report.get('context'), 'source archive context must match its review')
                context(record.get('context'), 'source archive.context')
                timestamp(record.get('recorded_at'), 'source archive.recorded_at')
                snapshot = self.read_ref(record.get('snapshot'), 'source archive snapshot')
                need(snapshot.get('context') == report['context'], 'source archive snapshot must match review context')
                snapshot_files = array(snapshot.get('files'), 'source archive snapshot.files')
                need(digest({'files': snapshot_files, 'policy': mapping(snapshot.get('policy'), 'snapshot.policy')}) == report['context']['source'],
                     'source archive snapshot does not reproduce the source digest')
                inputs = {self.ref_key(ref) for ref in array(report.get('inputs'), 'source archive review.inputs')}
                file_keys = {self.ref_key(ref) for ref in snapshot_files}
                entries = array(record.get('archives'), 'source archive.archives')
                need(bool(entries), 'source archive entries must not be empty')
                for entry in entries:
                    mapping(entry, 'source archive entry')
                    source = mapping(entry.get('source'), 'source archive source')
                    source_path = self.persistent_path(source.get('path'))
                    self.archive_source_allowed(source_path, protected)
                    key = self.ref_key(source)
                    need(key in inputs and key in file_keys, 'archived source must appear in the review inputs and source snapshot')
                    archive = mapping(entry.get('archive'), 'source archive archive')
                    archive_path = self.persistent_path(archive.get('path'))
                    need(archive_path.is_relative_to(self.path('.vibe-flow/source-archives')), 'source copies must live in .vibe-flow/source-archives')
                    need(archive.get('sha256') == source.get('sha256'), 'archive must retain the exact reviewed source bytes')
                    self.read_ref(archive, 'archived source bytes', as_json=False)
                    mapping_key = (review_key, key)
                    need(mapping_key not in seen, 'duplicate source archive mapping')
                    seen.add(mapping_key)
                    self.archived_review_inputs[mapping_key] = archive

    def review_inputs(self, reference, report, historical=True):
        result, paths = [], set()
        for item in array(report.get('inputs'), 'review.inputs'):
            key = self.ref_key(item)
            need(key[0] not in paths, 'review.inputs: duplicate file reference ' + item['path'])
            paths.add(key[0])
            archived = self.archived_review_inputs.get((self.ref_key(reference), key)) if historical else None
            if archived is None:
                raw = self.read_ref(item, 'review.inputs', as_json=False)
            else:
                # The exact old review and snapshot explicitly retain these candidate bytes.
                raw = self.read_ref(archived, 'archived review input', as_json=False)
            result.append((item, raw))
        return result

    def review_attempt_error(self, raw, review_count=None, prior_attempts=None):
        obj = None
        try:
            obj = parse_json(raw, 'raw review attempt')
            existing = self.records['reviews'] if review_count is None else self.records['reviews'][:review_count]
            reports = [*existing, ({'path': '.vibe-flow/reviews/probe.json', 'sha256': sha(raw)}, obj)]
            unique_ids([item for _, item in reports], 'review attempt collection')
            probe = Project(self.root)
            probe.state = dict(self.state, review_attempts=self.state.get('review_attempts', []) if prior_attempts is None else prior_attempts)
            probe.records = dict(self.records, reviews=reports)
            probe.archived_review_inputs = self.archived_review_inputs
            probe.validate_reviews()
            if probe.diagnostics:
                return obj, '; '.join(x['message'] for x in probe.diagnostics)
        except (Invalid, Missing, OSError) as exc:
            return obj, str(exc)
        raise Invalid('valid review must be registered as a review, never as an invalid attempt')

    def attempt_session_history(self):
        history = {}
        for attempt in self.state.get('review_attempts', []):
            with self.inspect('attempt session history'):
                floor = attempt.get('review_count')
                need(type(floor) is int and floor >= 0, 'invalid attempt review_count')
                raw = self.read_ref(attempt.get('raw'), 'attempt.raw', as_json=False)
                try:
                    obj = parse_json(raw, 'attempt.raw')
                except Invalid:
                    continue
                session = obj.get('session_id')
                if isinstance(session, str) and session.strip():
                    history.setdefault(floor, set()).add(session)
        return history

    def validate_attempt_producers(self):
        """A raw reviewer cannot produce later evidence; preserve legitimate earlier production."""
        for attempt in self.state.get('review_attempts', []):
            with self.inspect('attempt producer separation'):
                raw = self.read_ref(attempt.get('raw'), 'attempt.raw', as_json=False)
                try:
                    obj = parse_json(raw, 'attempt.raw')
                except Invalid:
                    continue
                session = obj.get('session_id')
                if not isinstance(session, str) or not session.strip():
                    continue
                matching = [(index, ref) for index, (ref, evidence) in enumerate(self.records['evidence'])
                            if evidence.get('session_id') == session]
                if not matching:
                    continue
                if 'evidence_count' in attempt:
                    floor = attempt['evidence_count']
                    need(type(floor) is int and 0 <= floor <= len(self.state['evidence']), 'invalid attempt evidence_count')
                    need(all(index < floor for index, _ in matching),
                         'raw reviewer session cannot produce subsequent evidence: ' + session)
                    continue
                # v3 attempts have no evidence_count. Immutable manifests retain real registration order.
                attempt_order = None
                evidence_order = {}
                for order, transaction in enumerate(self.state.get('transactions', [])):
                    manifest = self.read_ref(transaction.get('manifest'), 'legacy registration manifest')
                    for entry in manifest.get('review_attempts', []):
                        if entry.get('id') == attempt['id'] and self.path(entry.get('path')) == self.path(attempt['raw']['path']):
                            if attempt_order is None:
                                attempt_order = order
                    for path in manifest.get('evidence', []):
                        evidence_order.setdefault(self.path(path), order)
                need(attempt_order is not None and all(self.path(ref['path']) in evidence_order for _, ref in matching),
                     'legacy raw-reviewer/evidence ordering is unknown; inspect immutable registration history')
                need(all(evidence_order[self.path(ref['path'])] < attempt_order for _, ref in matching),
                     'raw reviewer session cannot produce subsequent evidence: ' + session)

    def validate_attempts(self):
        seen_paths = {self.path(ref['path']) for ref in self.state['reviews']}
        attempts = self.state.get('review_attempts', [])
        with self.inspect('review_attempts'):
            unique_ids(attempts, 'review_attempts')
        for attempt_index, attempt in enumerate(attempts):
            with self.inspect('review_attempts'):
                ident = text(attempt.get('id'), 'attempt.id')
                raw = self.read_ref(attempt.get('raw'), 'attempt.raw', as_json=False)
                path = self.path(attempt['raw']['path'])
                need(path.parent == self.path('.vibe-flow/reviews') and path.suffix == '.json',
                     'raw attempt must remain directly in reviews with its original JSON filename')
                need(path not in seen_paths, 'registered reviews cannot become attempts; duplicate attempt path')
                seen_paths.add(path)
                floor = attempt.get('review_count')
                need(type(floor) is int and 0 <= floor <= len(self.records['reviews']), 'invalid attempt review_count')
                obj, _ = self.review_attempt_error(raw, review_count=floor, prior_attempts=attempts[:attempt_index])
                expected_scope = obj.get('scope') if obj else None
                if expected_scope == 'task' and isinstance(obj.get('task_id'), str) and obj['task_id'].strip():
                    need(attempt.get('scope') == 'task' and attempt.get('task_id') == obj['task_id'],
                         'attempt scope must match the original task review')
                else:
                    need(attempt.get('scope') == 'delivery', 'unscoped attempt requires delivery review')
                text(attempt.get('reason'), 'attempt.reason')
                text(attempt.get('validation_error'), 'attempt.validation_error')
                timestamp(attempt.get('recorded_at'), 'attempt.recorded_at')
                floor = attempt.get('review_count')
                need(type(floor) is int and 0 <= floor <= len(self.records['reviews']), 'invalid attempt review_count')
                if 'evidence_count' in attempt:
                    need(type(attempt['evidence_count']) is int and 0 <= attempt['evidence_count'] <= len(self.state['evidence']),
                         'invalid attempt evidence_count')
                self.attempts[ident] = attempt
        for disposition in self.state.get('attempt_dispositions', []):
            with self.inspect('attempt_dispositions'):
                ident = text(disposition.get('attempt_id'), 'disposition.attempt_id')
                need(ident in self.attempts, 'disposition references unknown attempt')
                report = self.read_ref(disposition.get('review'), 'disposition.review')
                timestamp(disposition.get('recorded_at'), 'disposition.recorded_at')
                # A once-valid recovery can become stale; its history remains and the attempt reopens.
                try:
                    self.validate_disposition(self.attempts[ident], report, disposition['review'])
                except (Invalid, Missing):
                    self.disposed_attempts.discard(ident)
                    continue
                self.disposed_attempts.add(ident)

    def validate_disposition(self, attempt, report, reference):
        registered = self.records['reviews']
        indices = [i for i, (ref, _) in enumerate(registered) if self.ref_key(ref) == self.ref_key(reference)]
        need(bool(indices) and indices[0] >= attempt['review_count'], 'attempt requires a newly registered review')
        need(self.same_scope(attempt, report), 'attempt disposition must use the same scope')
        if attempt['scope'] == 'delivery':
            need(report['context'] == self.current(), 'delivery attempt disposition must bind the current candidate')
        need(report['completed'] and report['verdict'] == 'pass', 'attempt disposition requires a complete passing review')
        raw = self.read_ref(attempt['raw'], 'attempt.raw', as_json=False)
        try:
            original = parse_json(raw, 'attempt.raw')
        except Invalid:
            original = {}
        need(report['session_id'] != original.get('session_id'), 'attempt disposition requires a fresh independent session')
        need(self.ref_key(attempt['raw']) in {self.ref_key(x) for x in report['inputs']},
             'disposition review must read the complete raw attempt')
        claims = [x for x in array(report.get('attempt_resolutions', []), 'review.attempt_resolutions')
                  if mapping(x, 'attempt resolution').get('attempt_id') == attempt['id']]
        need(len(claims) == 1, 'review must explicitly resolve the attempt exactly once')
        text(claims[0].get('reason'), 'attempt resolution.reason')
        need(bool(self.refs(claims[0].get('evidence'), 'attempt resolution.evidence', as_json=False)),
             'attempt disposition must cite re-verification evidence')
        self.validate_resolution_materials(report)
        # Do not bypass open findings in ordinary, structurally valid review records.
        need(not self.open_findings(report['scope'], report.get('task_id')), 'ordinary blocking findings remain unresolved')
        peers = [obj for _, obj in registered if self.same_scope(obj, report) and obj['context'] == report['context']]
        need(peers[-1]['id'] == report['id'], 'attempt disposition must use the latest review for its candidate')

    def pending_attempts(self):
        return sorted(set(self.attempts) - self.disposed_attempts)

    def diagnose(self):
        result = {'ok': not self.diagnostics, 'revision': self.state['revision'] if self.state else None,
                  'diagnostics': list(self.diagnostics), 'pending_attempts': self.pending_attempts(),
                  'gate_eligible': not self.diagnostics and not self.pending_attempts(),
                  'inspection_required': bool(self.diagnostics)}
        if not self.diagnostics:
            with self.inspect('status'):
                result['status'] = self.status()
            result['diagnostics'] = list(self.diagnostics)
            result['ok'] = not self.diagnostics
            result['gate_eligible'] = not self.diagnostics and not self.pending_attempts()
            result['inspection_required'] = bool(self.diagnostics)
        return result

    def impact(self):
        if self.state is None:
            raise Missing('no workflow state to compare', 'requirements')
        self.require_readable()
        current = self.current()
        tasks = []
        for task_id, task in self.tasks().items():
            history = [x for x in self.state['task_passes'] if x.get('task_id') == task_id]
            reasons = []
            if not history:
                reasons.append('no recorded task pass')
            elif not self.historical_pass(task_id):
                last = history[-1]
                if any(last.get('context', {}).get(k) != current[k] for k in ('requirements', 'design')):
                    reasons.append('requirements or design contract changed; task re-verification required')
                if last.get('task_spec') != digest(task):
                    reasons.append('task specification or task document changed')
                failed_deps = [dep for dep in task['depends_on'] if not self.historical_pass(dep)]
                if failed_deps:
                    reasons.append('dependency passes invalid: ' + ', '.join(failed_deps))
                if not reasons:
                    reasons.append('recorded evidence or independent review no longer satisfies the task gate')
            tasks.append({'task_id': task_id, 'historical_pass_valid': not reasons, 'reasons': reasons})
        confirmations = {}
        for name in ('requirements', 'design'):
            try:
                self.confirmation(name)
                confirmations[name] = True
            except Missing:
                confirmations[name] = False
        old = self.state.get('delivery')
        changes = [k for k in CONTEXT_KEYS if old and old.get('context', {}).get(k) != current[k]]
        return {'ok': True, 'revision': self.state['revision'], 'context': current,
                'confirmations_current': confirmations, 'tasks': tasks,
                'delivery': {'recorded': old is not None, 'changed_context': changes,
                             'current_pass_valid': bool(self.status().get('ok'))},
                'pending_attempts': self.pending_attempts(),
                'policy': 'Contract changes re-verify all tasks; unchanged task history survives plan extension and source changes; delivery always checks the current candidate.'}

    def file_ref(self, relative):
        path = self.persistent_path(relative)
        need(path.is_file(), 'registration file does not exist: ' + relative)
        return {'path': path.relative_to(self.root).as_posix(), 'sha256': sha(path.read_bytes())}

    def register(self, manifest_path, expected_revision):
        self.require_readable(allow_unregistered=True)
        need(self.state is not None, 'initialize workflow before registration')
        manifest_ref = self.file_ref(manifest_path)
        manifest = self.read_ref(manifest_ref, 'registration manifest')
        ident = text(manifest.get('id'), 'manifest.id')
        allowed = {'id', 'contracts', 'confirmations', 'evidence', 'reviews', 'review_attempts',
                   'attempt_dispositions', 'operations', 'reroute', 'clear_reroute', 'source_archives'}
        need(set(manifest).issubset(allowed), 'unknown registration manifest field')
        previous = [x for x in self.state.get('transactions', []) if x['id'] == ident]
        if previous:
            need(previous[-1]['manifest']['sha256'] == manifest_ref['sha256'], 'transaction id already used for different manifest bytes')
            for reference in previous[-1]['files']:
                self.read_ref(reference, 'idempotent retry file', as_json=False)
            return {'ok': True, 'revision': self.state['revision'], 'idempotent': True, 'transaction_id': ident}
        if self.state['revision'] != expected_revision:
            raise Conflict('expected revision does not match current state')
        original_source = self.source()['source']
        original = copy.deepcopy(self.state)
        updated = copy.deepcopy(self.state)
        files = []
        def reference(path):
            ref = self.file_ref(path)
            files.append(ref)
            return ref
        for key in ('transactions', 'contract_history', 'operation_history', 'reroute_history', 'review_attempts', 'attempt_dispositions', 'source_archives'):
            updated.setdefault(key, [])
        for name, path in mapping(manifest.get('contracts', {}), 'manifest.contracts').items():
            need(name in ('requirements', 'design', 'plan'), 'unknown contract name')
            ref = reference(path)
            old = updated['contracts'].get(name)
            if old and self.ref_key(old) == self.ref_key(ref):
                continue
            history = updated['contract_history']
            if old and old not in history:
                history.append(old)
            known = [*history, *updated['contracts'].values()]
            need(all(self.path(x['path']) != self.path(ref['path']) or x['sha256'] == ref['sha256'] for x in known),
                 'contract replacement must use a new immutable file')
            updated['contracts'][name] = ref
        for kind in ('confirmations', 'evidence', 'reviews'):
            for path in array(manifest.get(kind, []), 'manifest.' + kind):
                ref = reference(path)
                if ref not in updated[kind]:
                    updated[kind].append(ref)
        for entry in array(manifest.get('source_archives', []), 'manifest.source_archives'):
            mapping(entry, 'manifest source archive')
            need(set(entry) == {'review_id', 'snapshot', 'archives'}, 'source archive requires review_id, snapshot, archives')
            reports = [(ref, self.read_ref(ref, 'source archive review')) for ref in updated['reviews']]
            matched = [(ref, obj) for ref, obj in reports if obj.get('id') == entry['review_id']]
            need(len(matched) == 1, 'source archive must identify one registered or newly registering review')
            review_ref, report = matched[0]
            snapshot_ref = reference(entry['snapshot'])
            snapshot = self.read_ref(snapshot_ref, 'source archive snapshot')
            source_probe = Project(self.root)
            source_probe.state = updated
            current_snapshot = source_probe.source()
            need(snapshot.get('context') == source_probe.current() == report.get('context'),
                 'source archive registration requires the live reviewed candidate')
            need(snapshot.get('files') == current_snapshot['files'] and snapshot.get('policy') == current_snapshot['policy'],
                 'source archive registration must match the complete live source snapshot')
            copies = []
            for pair in array(entry['archives'], 'source archive.archives'):
                mapping(pair, 'source archive pair')
                need(set(pair) == {'source', 'archive'}, 'source archive pair requires source and archive')
                # Source is deliberately absent from immutable transaction.files: the copy retains it.
                original_ref = self.file_ref(pair['source'])
                archive_ref = reference(pair['archive'])
                need(original_ref['sha256'] == archive_ref['sha256'], 'source archive must match live original bytes')
                copies.append({'source': original_ref, 'archive': archive_ref})
            updated['source_archives'].append({'review': review_ref, 'snapshot': snapshot_ref, 'context': report['context'],
                                               'archives': copies, 'recorded_at': now()})
        for entry in array(manifest.get('review_attempts', []), 'manifest.review_attempts'):
            mapping(entry, 'manifest review attempt')
            need(set(entry).issubset({'id', 'path', 'scope', 'task_id', 'reason'}), 'unknown review attempt field')
            ref = reference(entry.get('path'))
            obj, error = self.review_attempt_error(self.read_ref(ref, 'raw attempt', as_json=False))
            attempt = {key: entry[key] for key in ('id', 'scope', 'task_id', 'reason') if key in entry}
            attempt.update(raw=ref, validation_error=error, recorded_at=now(), review_count=len(original['reviews']),
                           evidence_count=len(original['evidence']))
            updated['review_attempts'].append(attempt)
        operations = mapping(manifest.get('operations', {}), 'manifest.operations')
        need(set(operations).issubset({'start', 'finish'}), 'unknown operations action')
        for entry in array(operations.get('start', []), 'operations.start'):
            mapping(entry, 'operation start')
            need(set(entry) == {'id', 'description'}, 'operation start requires only id and description')
            text(entry['id'], 'operation.id')
            text(entry['description'], 'operation.description')
            used = {x['id'] for x in updated['active_operations']} | {x['id'] for x in updated['operation_history']}
            need(entry['id'] not in used, 'operation id already used')
            updated['active_operations'].append(dict(entry))
            updated['operation_history'].append(dict(entry, action='start', recorded_at=now()))
        for entry in array(operations.get('finish', []), 'operations.finish'):
            mapping(entry, 'operation finish')
            need(set(entry) == {'id', 'reason', 'evidence'}, 'operation finish requires id, reason, evidence')
            ident_ = text(entry['id'], 'operation.id')
            need(any(x['id'] == ident_ for x in updated['active_operations']), 'operation is not active')
            text(entry['reason'], 'operation.reason')
            ref = reference(entry['evidence'])
            updated['operation_history'].append(dict(entry, evidence=ref, action='finish', recorded_at=now()))
            updated['active_operations'] = [x for x in updated['active_operations'] if x['id'] != ident_]
        need(not ('reroute' in manifest and 'clear_reroute' in manifest), 'cannot set and clear reroute together')
        for key in ('reroute', 'clear_reroute'):
            if key not in manifest:
                continue
            entry = mapping(manifest[key], 'manifest.' + key)
            required = {'reason', 'evidence', 'stage'} if key == 'reroute' else {'reason', 'evidence'}
            need(set(entry) == required, 'invalid ' + key + ' fields')
            text(entry['reason'], key + '.reason')
            if key == 'reroute':
                need(entry['stage'] in ROUTES, 'invalid reroute stage')
            else:
                need(updated.get('reroute') is not None, 'no reroute to clear')
            record = dict(entry, evidence=reference(entry['evidence']))
            updated['reroute_history'].append(dict(record, action=key, previous=updated.get('reroute'), recorded_at=now()))
            updated['reroute'] = record if key == 'reroute' else None
        candidate = Project(self.root)
        candidate.load(recovery=True, state=updated)
        candidate.require_readable(allow_unregistered=True)
        for name in manifest.get('contracts', {}):
            candidate.contract(name)
        new_review_paths = {self.path(path) for path in manifest.get('reviews', [])}
        original_review_paths = {self.path(ref['path']) for ref in original['reviews']}
        for ref, report in candidate.records['reviews']:
            if self.path(ref['path']) in new_review_paths - original_review_paths:
                candidate.review_inputs(ref, report, historical=False)
        for entry in array(manifest.get('attempt_dispositions', []), 'manifest.attempt_dispositions'):
            mapping(entry, 'attempt disposition')
            need(set(entry) == {'attempt_id', 'review_id'}, 'disposition requires attempt_id and review_id')
            need(entry['attempt_id'] in candidate.attempts, 'unknown attempt id')
            need(entry['review_id'] in candidate.review_ids, 'unknown review id')
            ref, report = candidate.review_ids[entry['review_id']]
            need(report['context'] == candidate.current(), 'new attempt disposition must bind the current candidate')
            candidate.validate_disposition(candidate.attempts[entry['attempt_id']], report, ref)
            need(not any(x['attempt_id'] == entry['attempt_id'] and x['review'] == ref for x in updated['attempt_dispositions']),
                 'duplicate attempt disposition')
            updated['attempt_dispositions'].append({'attempt_id': entry['attempt_id'], 'review': ref, 'recorded_at': now()})
        updated['revision'] += 1
        updated['transactions'].append({'id': ident, 'manifest': manifest_ref, 'files': files, 'recorded_at': now(),
                                        'revision': updated['revision']})
        baseline = candidate.source()['source']
        def verify():
            original_check = Project(self.root)
            original_check.state = original
            if original_check.source()['source'] != original_source:
                raise Conflict('project source changed during registration')
            fresh = Project(self.root)
            fresh.load(recovery=True, state=copy.deepcopy(updated))
            fresh.require_readable(allow_unregistered=True)
            if fresh.source()['source'] != baseline:
                raise Conflict('project source changed during registration')
            for name in manifest.get('contracts', {}):
                fresh.contract(name)
            for ref, report in fresh.records['reviews']:
                if self.path(ref['path']) in new_review_paths - original_review_paths:
                    fresh.review_inputs(ref, report, historical=False)
            for entry in manifest.get('attempt_dispositions', []):
                ref, report = fresh.review_ids[entry['review_id']]
                need(report['context'] == fresh.current(), 'disposition candidate changed during registration')
                fresh.validate_disposition(fresh.attempts[entry['attempt_id']], report, ref)
        self.write_atomic(updated, self.state_raw, verify=verify)
        return {'ok': True, 'revision': updated['revision'], 'idempotent': False, 'transaction_id': ident,
                'diagnostics': candidate.diagnostics}

    def project_rules(self, plan):
        """Validate retained rule copies without requiring historical live bytes."""
        if 'project_rules' not in plan:
            return []
        rules = array(plan['project_rules'], 'plan.project_rules')
        need(bool(rules), 'plan.project_rules must not be empty when present')
        seen = set()
        for rule in rules:
            mapping(rule, 'project rule')
            live = self.persistent_path(rule.get('path'))
            need(live not in seen, 'duplicate project rule path: ' + rule['path'])
            seen.add(live)
            raw = self.read_ref(rule.get('snapshot'), 'project rule.snapshot', as_json=False)
            saved = self.persistent_path(rule['snapshot']['path'])
            need(live != saved and not (live.exists() and live.samefile(saved)),
                 'project rule live path must differ from immutable snapshot')
            try:
                content = raw.decode('utf-8-sig')
            except UnicodeError as exc:
                raise Invalid('project rule snapshot must be UTF-8 text') from exc
            need(bool(content.strip()), 'project rule snapshot must not be empty')
        return rules

    def guard_project_rules(self):
        rules = self.project_rules(self.contract('plan'))
        source_paths = {self.path(ref['path']) for ref in self.source()['files']} if rules else set()
        for rule in rules:
            live = self.persistent_path(rule['path'])
            try:
                matched = live.is_file() and sha(live.read_bytes()) == rule['snapshot']['sha256']
            except OSError:
                matched = False
            if not matched:
                raise Missing('project rule missing or changed: ' + rule['path'] +
                              '; restore its recorded bytes or version the plan and rule snapshot', 'plan')
            if live not in source_paths:
                raise Missing('project rule is excluded from the source snapshot: ' + rule['path'] +
                              '; retain critical rules as candidate inputs', 'plan')

    def bound_project(self, candidate):
        """Resolve original contracts for historical evidence, never today's mapping."""
        if all(self.state['contracts'].get(name, {}).get('sha256') == candidate[name]
               for name in ('requirements', 'design', 'plan')):
            return self
        references = [*self.state['contracts'].values(), *self.state.get('contract_history', [])]
        for _, report in self.records['reviews']:
            references.extend(array(report.get('inputs'), 'review.inputs'))
        original = Project(self.root)
        original.state = dict(self.state, contracts={})
        original.records = self.records
        for name in ('requirements', 'design', 'plan'):
            matched = [ref for ref in references if mapping(ref, 'contract input').get('sha256') == candidate[name]]
            if not matched:
                raise Missing('evidence lacks version-bound ' + name + ' contract', 'plan')
            original.state['contracts'][name] = matched[0]
        original.contract('plan')
        return original

    def design_evidence(self, evidence, candidate, kind, task_id=None, host_id=None):
        original = self.bound_project(candidate)
        design = original.contract('design')
        checks = unique_ids(design.get('checks', []), 'design.checks')
        baseline_keys = {self.ref_key(ref) for ref in [design['document'], *design.get('attachments', [])]}
        route = 'build' if kind == 'self_check' else 'verify'
        needed = set(checks)
        if kind == 'self_check':
            tasks = original.tasks()
            need(task_id in tasks, 'design evidence task is not in its original plan')
            needed = set(tasks[task_id].get('design_checks', []))
        elif kind == 'host_run':
            requirements = original.contract('requirements')
            hosts = unique_ids(requirements['hosts'], 'requirements.hosts')
            need(host_id in hosts, 'design evidence host is not in its original requirements')
            required = [item['id'] for item in requirements['acceptance'] if item['required']]
            covered = set(hosts[host_id].get('acceptance', required))
            needed = {ident for ident, check in checks.items() if covered.intersection(check['acceptance'])}
        outcomes = unique_ids(evidence.get('design_checks', []), 'evidence.design_checks')
        for ident, item in outcomes.items():
            if ident not in checks or ident not in needed:
                raise Missing(kind + ' contains unknown or out-of-scope design check: ' + ident, route)
            if item['reference'] != checks[ident]['reference']:
                raise Missing(kind + ' design baseline does not match approved reference: ' + ident, route)
            if any(self.ref_key(ref) in baseline_keys for ref in item['observed']):
                raise Missing(kind + ' observed output reuses a design baseline: ' + ident, route)
        lacking = sorted(ident for ident in needed if outcomes.get(ident, {}).get('result') != 'pass')
        if lacking:
            raise Missing(kind + ' design checks not passed: ' + ', '.join(lacking), route)

    def contract(self, name):
        if name in self.contracts:
            return self.contracts[name]
        ref = self.state['contracts'].get(name)
        if not ref:
            raise Missing('missing ' + name + ' contract', name)
        obj = self.read_ref(ref, name)
        self.read_ref(obj.get('document'), name + '.document', as_json=False)
        self.refs(obj.get('attachments', []), name + '.attachments', as_json=False)
        if name == 'requirements':
            accept = unique_ids(obj.get('acceptance'), 'requirements.acceptance')
            need(bool(accept), 'requirements.acceptance must not be empty')
            for item in accept.values():
                need(type(item.get('required')) is bool, 'acceptance.required must be a boolean')
            required = {item['id'] for item in accept.values() if item['required']}
            need(bool(required), 'at least one acceptance must be required')
            hosts = unique_ids(obj.get('hosts'), 'requirements.hosts')
            need(bool(hosts), 'at least one target host is required')
            covered = set()
            for host_id, host in hosts.items():
                if 'acceptance' in host:
                    acceptance = array(host['acceptance'], host_id + '.acceptance')
                    need(bool(acceptance), host_id + ' must cover acceptance items')
                    need(all(isinstance(x, str) for x in acceptance), host_id + ' acceptance ids must be strings')
                    need(len(acceptance) == len(set(acceptance)), host_id + ' contains duplicate acceptance ids')
                    need(set(acceptance).issubset(accept), host_id + ' references unknown acceptance ids')
                    need(set(acceptance).issubset(required), host_id + ' must reference only required acceptance ids')
                    covered.update(acceptance)
                else:
                    covered.update(required)
            need(required.issubset(covered),
                 'hosts do not cover required acceptance: ' + ', '.join(sorted(required - covered)))
            for pattern in array(obj.get('source_excludes', []), 'source_excludes'):
                text(pattern, 'source exclusion')
                normalized = pattern.replace('\\', '/')
                need(not PurePosixPath(normalized).is_absolute() and not PureWindowsPath(normalized).drive
                     and '..' not in PurePosixPath(normalized).parts,
                     'source exclusion must be relative to project root')
        elif name == 'design':
            requirements = self.contract('requirements')
            if 'checks' in obj:
                checks = unique_ids(obj['checks'], 'design.checks')
                need(bool(checks), 'design.checks must not be empty when present')
                known = {item['id'] for item in requirements['acceptance']}
                references = [obj['document'], *obj.get('attachments', [])]
                for ident, check in checks.items():
                    acceptance = array(check.get('acceptance'), ident + '.acceptance')
                    need(bool(acceptance), ident + ' must cover acceptance items')
                    need(all(isinstance(item, str) for item in acceptance), ident + ' acceptance ids must be strings')
                    need(len(acceptance) == len(set(acceptance)), ident + ' contains duplicate acceptance ids')
                    need(set(acceptance).issubset(known), ident + ' references unknown acceptance ids')
                    need(check.get('kind') in ('visual', 'behavior'), ident + ' kind must be visual or behavior')
                    self.read_ref(check.get('reference'), ident + '.reference', as_json=False)
                    need(check['reference'] in references, ident + ' reference must be the design document or an attachment')
            if obj.get('requirements_sha256') != self.state['contracts']['requirements']['sha256']:
                raise Missing('design is based on a different requirements version', 'design')
        elif name == 'plan':
            design = self.contract('design')
            self.project_rules(obj)
            checks = unique_ids(design.get('checks', []), 'design.checks')
            checked = set()
            for upstream in ('requirements', 'design'):
                if obj.get(upstream + '_sha256') != self.state['contracts'][upstream]['sha256']:
                    raise Missing('plan is based on a different ' + upstream + ' version', 'plan')
            tasks = unique_ids(obj.get('tasks'), 'plan.tasks')
            need(bool(tasks), 'plan.tasks must not be empty')
            known = set(x['id'] for x in self.contract('requirements')['acceptance'])
            covered = set()
            for task_id, task in tasks.items():
                self.read_ref(task.get('document'), task_id + '.document', as_json=False)
                acceptance = array(task.get('acceptance'), task_id + '.acceptance')
                need(bool(acceptance), task_id + ' must cover acceptance items')
                need(all(isinstance(x, str) for x in acceptance), task_id + ' acceptance ids must be strings')
                need(len(acceptance) == len(set(acceptance)), task_id + ' contains duplicate acceptance ids')
                need(set(acceptance).issubset(known), task_id + ' references unknown acceptance ids')
                covered.update(acceptance)
                if checks and 'design_checks' not in task:
                    raise Missing(task_id + ' must map design_checks (use [] only if unaffected)', 'plan')
                mapped = array(task.get('design_checks', []), task_id + '.design_checks')
                need(all(isinstance(ident, str) for ident in mapped), task_id + ' design check ids must be strings')
                need(len(mapped) == len(set(mapped)), task_id + ' contains duplicate design check ids')
                need(set(mapped).issubset(checks), task_id + ' references unknown design check ids')
                for ident in mapped:
                    need(bool(set(checks[ident]['acceptance']).intersection(acceptance)),
                         task_id + ' design check acceptance does not intersect task acceptance: ' + ident)
                checked.update(mapped)
                deps = array(task.get('depends_on'), task_id + '.depends_on')
                need(all(isinstance(x, str) for x in deps), task_id + ' dependency ids must be strings')
                need(len(deps) == len(set(deps)), task_id + ' contains duplicate dependencies')
                need(set(deps).issubset(tasks) and task_id not in deps, task_id + ' invalid dependencies')
            if not set(checks).issubset(checked):
                raise Missing('plan does not cover design checks: ' + ', '.join(sorted(set(checks) - checked)), 'plan')
            visiting, done = set(), set()
            def visit(task_id):
                need(task_id not in visiting, 'plan task dependency cycle')
                if task_id in done:
                    return
                visiting.add(task_id)
                for parent in tasks[task_id]['depends_on']:
                    visit(parent)
                visiting.remove(task_id)
                done.add(task_id)
            for task_id in tasks:
                visit(task_id)
            required = {x['id'] for x in self.contract('requirements')['acceptance'] if x['required']}
            if not required.issubset(covered):
                raise Missing('plan does not cover required acceptance: ' + ', '.join(sorted(required - covered)), 'plan')
        self.contracts[name] = obj
        return obj

    def validate_confirmations(self):
        for _, obj in self.records['confirmations']:
            with self.inspect('validate_confirmations'):
                need(obj.get('contract') in ('requirements', 'design'), 'confirmation.contract is invalid')
                hash_value(obj.get('contract_sha256'), 'confirmation.contract_sha256')
                need(obj.get('decision') in ('approved', 'rejected'), 'confirmation.decision is invalid')
                need(obj.get('actor') == 'user', 'confirmation.actor must be user')
                self.read_ref(obj.get('evidence'), 'confirmation original user text', as_json=False)

    def confirmation(self, name):
        self.contract(name)
        digest_ = self.state['contracts'][name]['sha256']
        matches = [obj for _, obj in self.records['confirmations']
                   if obj['contract'] == name and obj['contract_sha256'] == digest_]
        if not matches or matches[-1]['decision'] != 'approved':
            raise Missing('current ' + name + ' has no user approval bound to its exact version', name)

    def validate_evidence(self):
        for _, obj in self.records['evidence']:
            with self.inspect('validate_evidence'):
                need(obj.get('kind') in ('self_check', 'final_check', 'host_run'), 'unknown evidence kind')
                text(obj.get('session_id'), 'evidence.session_id')
                timestamp(obj.get('timestamp'), 'evidence.timestamp')
                text(obj.get('environment'), 'evidence.environment')
                context(obj.get('context'), 'evidence.context')
                if obj['kind'] == 'self_check':
                    text(obj.get('task_id'), 'self_check.task_id')
                outcomes = unique_ids(obj.get('acceptance'), 'evidence.acceptance')
                need(bool(outcomes), 'evidence.acceptance must not be empty')
                for result in outcomes.values():
                    need(result.get('result') in ('pass', 'fail', 'blocked'), 'acceptance result must be pass/fail/blocked')
                    for key in ('command', 'expected', 'actual'):
                        text(result.get(key), 'evidence acceptance.' + key)
                    self.read_ref(result.get('artifact'), 'acceptance artifact', as_json=False)
                for result in unique_ids(obj.get('design_checks', []), 'evidence.design_checks').values():
                    need(result.get('result') in ('pass', 'fail', 'blocked'), 'design check result must be pass/fail/blocked')
                    for key in ('command', 'expected', 'actual'):
                        text(result.get(key), 'evidence design check.' + key)
                    self.read_ref(result.get('reference'), 'design check.reference', as_json=False)
                    need(bool(self.read_ref(result.get('artifact'), 'design check.artifact', as_json=False)),
                         'design comparison artifact must not be empty')
                    observed = self.refs(result.get('observed'), 'design check.observed', as_json=False)
                    need(bool(observed) and all(bool(raw) for _, raw in observed),
                         'design check.observed must contain nonempty actual captures or logs')
                if obj['kind'] == 'host_run':
                    text(obj.get('host_id'), 'host_run.host_id')
                    install = mapping(obj.get('installation'), 'host_run.installation')
                    text(install.get('method'), 'installation.method')
                    need(type(install.get('clean_environment')) is bool, 'installation.clean_environment must be boolean')
                    self.read_ref(install.get('artifact'), 'installation artifact', as_json=False)
                    if 'package' in install:
                        self.read_ref(install['package'], 'installed delivery package', as_json=False)
                    launch = mapping(obj.get('launch'), 'host_run.launch')
                    text(launch.get('action'), 'launch.action')
                    self.read_ref(launch.get('artifact'), 'launch artifact', as_json=False)
                    actions = array(obj.get('actions'), 'host_run.actions')
                    need(bool(actions), 'host_run.actions must record real user journeys')
                    for action in actions:
                        mapping(action, 'host action')
                        text(action.get('action'), 'host action.action')
                        self.read_ref(action.get('artifact'), 'host action artifact', as_json=False)
                for artifact in array(obj.get('artifacts', []), 'evidence.artifacts'):
                    self.read_ref(artifact, 'evidence artifacts', as_json=False)

    def validate_reviews(self):
        sessions = set()
        producers = {item['session_id'] for _, item in self.records['evidence']
                     if isinstance(item.get('session_id'), str) and item['session_id'].strip()}
        attempt_sessions = self.attempt_session_history()
        for index, (reference, obj) in enumerate(self.records['reviews']):
            sessions.update(attempt_sessions.get(index, set()))
            with self.inspect('validate_reviews'):
                session = text(obj.get('session_id'), 'review.session_id')
                author = text(obj.get('author_session_id'), 'review.author_session_id')
                need(session != author, 'reviewer must not be its declared author session')
                need(session not in producers, 'reviewer session must never be a project evidence producer or implementer')
                need(session not in sessions, 'every review and re-review requires a fresh session_id')
                sessions.add(session)
                timestamp(obj.get('timestamp'), 'review.timestamp')
                need(obj.get('scope') in ('task', 'delivery'), 'review.scope must be task or delivery')
                if obj['scope'] == 'task':
                    text(obj.get('task_id'), 'review.task_id')
                context(obj.get('context'), 'review.context')
                need(type(obj.get('completed')) is bool, 'review.completed must be boolean')
                need(obj.get('verdict') in ('pass', 'fail', 'blocked'), 'review.verdict is invalid')
                inputs = self.review_inputs(reference, obj)
                findings = unique_ids(obj.get('findings'), 'review.findings')
                for finding in findings.values():
                    need(finding.get('severity') in ('blocker', 'suggestion'), 'finding.severity is invalid')
                    need(finding.get('route') in ROUTES, 'finding.route is invalid')
                    for field in ('requirement', 'impact', 'fix', 'retest'):
                        text(finding.get(field), 'finding.' + field)
                    refs = self.refs(finding.get('evidence'), 'finding.evidence', as_json=False)
                    need(bool(refs), 'finding must cite raw evidence')
                resolutions = array(obj.get('resolutions'), 'review.resolutions')
                resolved = set()
                for resolution in resolutions:
                    mapping(resolution, 'resolution')
                    prior_id = text(resolution.get('review_id'), 'resolution.review_id')
                    finding_id = text(resolution.get('finding_id'), 'resolution.finding_id')
                    key = (prior_id, finding_id)
                    need(key not in resolved, 'duplicate finding resolution in review')
                    resolved.add(key)
                    need(prior_id in self.review_ids, 'resolution must reference an earlier registered review')
                    previous_ref, previous = self.review_ids[prior_id]
                    need(finding_id in {x['id'] for x in previous['findings']}, 'resolution references unknown finding')
                    need(self.same_scope(obj, previous), 'finding resolution must use the same review scope')
                    need(resolution.get('decision') in ('closed', 'dismissed'), 'resolution.decision is invalid')
                    text(resolution.get('reason'), 'resolution.reason')
                    refs = self.refs(resolution.get('evidence'), 'resolution.evidence', as_json=False)
                    need(bool(refs), 'resolution must cite re-verification evidence')
                    need(self.ref_key(previous_ref) in {self.ref_key(x) for x, _ in inputs},
                         'resolution review.inputs must include original review')
                need(not (obj['verdict'] == 'pass' and any(x['severity'] == 'blocker' for x in findings.values())),
                     'passing review cannot contain blocking findings')
                if resolutions and obj['completed'] and obj['verdict'] != 'blocked':
                    try:
                        self.validate_resolution_materials(obj)
                    except (Missing, Invalid):
                        pass  # Preserve the report, but an invalid/stale closure closes nothing.
                    else:
                        self.valid_resolutions.add(obj['id'])
                self.review_ids[obj['id']] = (reference, obj)

    def validate_resolution_materials(self, review):
        """Use the same contracts and latest evidence rules as ordinary gates."""
        candidate = review['context']
        historical = Project(self.root)
        historical.state = dict(self.state, contracts={})
        historical.records = self.records
        for name in ('requirements', 'design', 'plan'):
            refs = [ref for ref in review['inputs'] if ref['sha256'] == candidate[name]]
            need(bool(refs), 'resolution review lacks version-bound ' + name + ' contract')
            historical.state['contracts'][name] = refs[0]
        historical.confirmation('requirements')
        historical.confirmation('design')
        historical.contract('plan')
        required = [item['id'] for item in historical.contract('requirements')['acceptance'] if item['required']]
        requested = []
        if review['scope'] == 'task':
            tasks = historical.tasks()
            need(review['task_id'] in tasks, 'resolution task is not in its plan')
            requested.append(('self_check', tasks[review['task_id']]['acceptance'], {'task_id': review['task_id']}))
        else:
            requested.append(('final_check', required, {}))
            requested.extend(('host_run', host.get('acceptance', required), {'host_id': host['id']})
                             for host in historical.contract('requirements')['hosts'])
        keys = {self.ref_key(ref) for ref in review['inputs']}
        producers = set()
        for kind, acceptance, filters in requested:
            reference, evidence = historical.select_evidence(kind, acceptance, candidate, **filters)
            need(self.ref_key(reference) in keys, 'resolution must include latest ' + kind + ' evidence')
            producers.add(evidence['session_id'])
        need(review['author_session_id'] in producers,
             'resolution author must identify a reviewed evidence producer')

    @staticmethod
    def same_scope(a, b):
        return a['scope'] == b['scope'] and (a['scope'] != 'task' or a.get('task_id') == b.get('task_id'))

    def source(self):
        if self.source_cache is not None:
            return self.source_cache
        req_ref = self.state['contracts'].get('requirements') if self.state else None
        excludes = self.contract('requirements').get('source_excludes', []) if req_ref else []
        excludes = [x.replace('\\', '/') for x in excludes]
        def excluded(relative):
            parts = PurePosixPath(relative).parts
            if any(part in DEFAULT_EXCLUDES and part not in ROOT_EXCLUDES for part in parts):
                return True
            if parts[0] in ROOT_EXCLUDES:
                return True
            return any(fnmatch.fnmatchcase(relative, pattern)
                       or fnmatch.fnmatchcase(relative + '/', pattern.rstrip('/') + '/')
                       or relative == pattern.rstrip('/')
                       or relative.startswith(pattern.rstrip('/') + '/') for pattern in excludes)
        files = []
        for base, dirs, names in os.walk(self.root, followlinks=False):
            keep = []
            for name in sorted(dirs):
                path = Path(base) / name
                relative = path.relative_to(self.root).as_posix()
                if excluded(relative):
                    continue
                need(not path.is_symlink(), 'source directory symlink requires explicit exclusion: ' + relative)
                need(path.resolve().is_relative_to(self.root), 'source path escapes project root: ' + relative)
                keep.append(name)
            dirs[:] = keep
            for name in sorted(names):
                path = Path(base) / name
                relative = path.relative_to(self.root).as_posix()
                if excluded(relative):
                    continue
                need(path.resolve().is_relative_to(self.root), 'source path escapes project root: ' + relative)
                need(path.is_file(), 'source entry is not a regular file: ' + relative)
                files.append({'path': relative, 'sha256': sha(path.read_bytes())})
        files.sort(key=lambda item: item['path'])
        policy = {'default_excludes': list(DEFAULT_EXCLUDES), 'root_only_excludes': list(ROOT_EXCLUDES), 'source_excludes': excludes,
                  'requirements_sha256': req_ref['sha256'] if req_ref else None}
        self.source_cache = {'source': digest({'files': files, 'policy': policy}), 'files': files, 'policy': policy}
        return self.source_cache

    def current(self):
        if self.current_context is None:
            for name in ('requirements', 'design', 'plan'):
                self.contract(name)
            self.current_context = {'source': self.source()['source']}
            self.current_context.update({name: self.state['contracts'][name]['sha256']
                                         for name in ('requirements', 'design', 'plan')})
        return self.current_context

    def guard(self):
        pending = self.pending_attempts()
        if pending:
            raise Missing('unresolved raw review attempts: ' + ', '.join(pending), 'review')
        if self.state['active_operations']:
            raise Missing('active operations require agent inspection before resuming or advancing', 'inspect')
        if self.state['reroute']:
            item = self.state['reroute']
            raise Missing('explicit reroute: ' + item['reason'], item['stage'])
        self.confirmation('requirements')
        self.confirmation('design')
        self.contract('plan')
        self.guard_project_rules()
        route = self.findings_route()
        if route in ('requirements', 'design', 'plan'):
            raise Missing('unresolved upstream blocker requires ' + route + ' work', route)

    def open_findings(self, scope=None, task_id=None):
        opened = {}
        for reference, review in self.records['reviews']:
            if scope is not None and (review['scope'] != scope or (scope == 'task' and review.get('task_id') != task_id)):
                continue
            for finding in review['findings']:
                if finding['severity'] == 'blocker':
                    opened[(review['id'], finding['id'])] = finding
            if review['id'] in self.valid_resolutions:
                for resolution in review['resolutions']:
                    opened.pop((resolution['review_id'], resolution['finding_id']), None)
        return opened

    def findings_route(self):
        findings = self.open_findings()
        if not findings:
            return None
        order = ('requirements', 'design', 'plan', 'build', 'verify')
        return min((x['route'] for x in findings.values()), key=order.index)

    def select_evidence(self, kind, required, candidate, task_id=None, host_id=None):
        matches = [(ref, obj) for ref, obj in self.records['evidence'] if obj['kind'] == kind
                   and obj['context'] == candidate and (task_id is None or obj.get('task_id') == task_id)
                   and (host_id is None or obj.get('host_id') == host_id)]
        if not matches:
            raise Missing('missing current ' + kind + ' evidence' + (' for ' + str(task_id or host_id) if task_id or host_id else ''))
        reference, evidence = matches[-1]
        results = {x['id']: x['result'] for x in evidence['acceptance']}
        lacking = sorted(x for x in required if results.get(x) != 'pass')
        if lacking:
            raise Missing(kind + ' acceptance not passed: ' + ', '.join(lacking))
        self.design_evidence(evidence, candidate, kind, task_id=task_id, host_id=host_id)
        if kind == 'host_run' and evidence['installation']['clean_environment'] is not True:
            raise Missing('host run must verify clean installation or a new-user environment: ' + str(host_id))
        return reference, evidence

    def review_gate(self, scope, candidate, evidence, task_id=None, chosen=None):
        reports = [(ref, obj) for ref, obj in self.records['reviews']
                   if obj['scope'] == scope and (scope != 'task' or obj.get('task_id') == task_id)
                   and obj['context'] == candidate]
        if chosen is not None:
            selected = [pair for pair in reports if self.ref_key(pair[0]) == self.ref_key(chosen)]
            if not selected:
                raise Missing('receipt review does not exist in registered immutable reviews')
            ref, review = selected[-1]
            if reports[-1][1]['id'] != review['id']:
                ref, review = reports[-1]
        elif reports:
            ref, review = reports[-1]
        else:
            raise Missing('missing independent ' + scope + ' review', 'review')
        if candidate == self.current():
            self.review_inputs(ref, review, historical=False)
        if not review['completed'] or review['verdict'] != 'pass':
            raise Missing('latest independent review is incomplete or not passing: ' + review['id'], 'review')
        authors = {obj['session_id'] for _, obj in evidence}
        if review['session_id'] in authors:
            raise Missing('review session wrote or operated its reviewed evidence', 'review')
        if review['author_session_id'] not in authors:
            raise Missing('review author_session_id does not identify a reviewed evidence producer', 'review')
        expected = {self.ref_key(self.state['contracts'][key]) for key in ('requirements', 'design', 'plan')}
        if candidate != self.current():
            expected = {key for key in expected if key[1] in (candidate['requirements'], candidate['design'])}
            matching_plan = [self.ref_key(x) for x in review['inputs'] if x['sha256'] == candidate['plan']]
            if not matching_plan:
                raise Missing('historical review lacks original plan input', 'review')
            expected.update(matching_plan)
        expected.update(self.ref_key(reference) for reference, _ in evidence)
        if not expected.issubset({self.ref_key(x) for x in review['inputs']}):
            raise Missing('review does not include all contract and selected evidence inputs', 'review')
        blocked = self.open_findings(scope, task_id)
        if blocked:
            raise Missing('unresolved blocking findings: ' + ', '.join(a + '/' + b for a, b in blocked),
                          min((x['route'] for x in blocked.values()), key=tuple(ROUTES).index))
        return ref, review

    def tasks(self):
        return {x['id']: x for x in self.contract('plan')['tasks']}

    def task_gate(self, task_id, candidate=None, chosen=None):
        tasks = self.tasks()
        need(task_id in tasks, 'unknown task id ' + task_id)
        candidate = candidate or self.current()
        evidence = [self.select_evidence('self_check', tasks[task_id]['acceptance'], candidate, task_id=task_id)]
        review = self.review_gate('task', candidate, evidence, task_id=task_id, chosen=chosen)
        original_plans = [x for x in review[1]['inputs'] if x['sha256'] == candidate['plan']]
        if not original_plans:
            raise Missing('task review lacks its original plan input', 'review')
        original_plan = self.read_ref(original_plans[0], 'reviewed original plan')
        self.read_ref(original_plan.get('document'), 'reviewed original plan document', as_json=False)
        original_tasks = unique_ids(original_plan.get('tasks'), 'reviewed original plan.tasks')
        if task_id not in original_tasks or digest(original_tasks[task_id]) != digest(tasks[task_id]):
            raise Missing('task specification changed since the reviewed implementation', 'build')
        return {'context': candidate, 'task_spec': digest(tasks[task_id]),
                'evidence': [x[0] for x in evidence], 'review': review[0]}

    def historical_pass(self, task_id, seen=None):
        if self.pending_attempts():
            return False
        seen = set() if seen is None else seen
        if task_id in seen:
            raise Missing('task dependency cycle while checking history')
        seen = seen | {task_id}
        task = self.tasks()[task_id]
        matching = []
        for receipt in self.state['task_passes']:
            mapping(receipt, 'task receipt')
            text(receipt.get('task_id'), 'task receipt.task_id')
            rc = context(receipt.get('context'), 'task receipt.context')
            hash_value(receipt.get('task_spec'), 'task receipt.task_spec')
            if receipt['task_id'] == task_id and receipt['task_spec'] == digest(task) and all(
                    rc[x] == self.current()[x] for x in ('requirements', 'design')):
                matching.append(receipt)
        if not matching:
            return False
        receipt = matching[-1]
        self.read_ref(receipt.get('review'), 'task receipt review')
        registered = {self.ref_key(ref) for ref, _ in self.records['evidence']}
        saved_evidence = self.refs(receipt.get('evidence'), 'task receipt evidence')
        if not saved_evidence or any(self.ref_key(ref) not in registered for ref, _ in saved_evidence):
            raise Missing('task receipt contains unregistered evidence: ' + task_id)
        try:
            gate = self.task_gate(task_id, receipt['context'], receipt.get('review'))
            if {self.ref_key(x) for x in gate['evidence']} != {self.ref_key(x) for x, _ in saved_evidence}:
                return False
            for dep in task['depends_on']:
                if not self.historical_pass(dep, seen):
                    return False
        except Missing:
            return False
        return True

    def check_task(self, task_id):
        self.guard()
        task = self.tasks().get(task_id)
        need(task is not None, 'unknown task id ' + task_id)
        for dep in task['depends_on']:
            if not self.historical_pass(dep):
                raise Missing('dependency task has not passed: ' + dep, 'build')
        return self.task_gate(task_id)

    def check_delivery(self):
        self.guard()
        for task_id in self.tasks():
            if not self.historical_pass(task_id):
                raise Missing('task has no valid reviewed historical pass: ' + task_id, 'build')
        required = [x['id'] for x in self.contract('requirements')['acceptance'] if x['required']]
        candidate = self.current()
        evidence = [self.select_evidence('final_check', required, candidate)]
        for host in self.contract('requirements')['hosts']:
            evidence.append(self.select_evidence('host_run', host.get('acceptance', required), candidate, host_id=host['id']))
        review = self.review_gate('delivery', candidate, evidence)
        if self.open_findings():
            raise Missing('unresolved blocking findings remain in the project', self.findings_route())
        return {'context': candidate, 'evidence': [x[0] for x in evidence], 'review': review[0]}

    def status(self):
        if self.state is None:
            return {'ok': False, 'next_skill': 'vibe-interview', 'reason': 'No workflow state; inspect existing project first, then interview only the gaps.',
                    'missing': ['project inventory and initialized workflow state'], 'inspection_required': True}
        result = {'revision': self.state['revision']}
        try:
            if self.pending_attempts():
                raise Missing('unresolved raw review attempts: ' + ', '.join(self.pending_attempts()), 'review')
            if self.state['active_operations']:
                raise Missing('Inspect active operations and record their actual disposition before resuming.', 'inspect')
            if self.state['reroute']:
                reroute = self.state['reroute']
                raise Missing(reroute['reason'], reroute['stage'])
            route = self.findings_route()
            if route:
                raise Missing('Unresolved blocker requires ' + route + ' work; read original findings.', route)
            self.guard()
            for task_id, task in self.tasks().items():
                if self.historical_pass(task_id):
                    continue
                if not all(self.historical_pass(dep) for dep in task['depends_on']):
                    continue
                try:
                    self.select_evidence('self_check', task['acceptance'], self.current(), task_id=task_id)
                except Missing as exc:
                    return dict(result, ok=False, next_skill='vibe-build', task_id=task_id,
                                reason='Task requires implementation or current self-check evidence.', missing=exc.messages)
                try:
                    self.task_gate(task_id)
                except Missing as exc:
                    return dict(result, ok=False, next_skill=ROUTES.get(exc.route, 'vibe-review'), task_id=task_id,
                                reason='Task self-check exists; create a fresh independent reviewer or resolve its findings.', missing=exc.messages)
                return dict(result, ok=False, next_skill='vibe-build', task_id=task_id,
                            reason='Task gate passes; record it with advance --task.', missing=['task advancement'])
            try:
                gate = self.check_delivery()
            except Missing as exc:
                return dict(result, ok=False, next_skill=ROUTES.get(exc.route, 'vibe-verify'), reason='Finish final verification or address its blocking findings for the current candidate.', missing=exc.messages)
            receipt = self.state.get('delivery')
            if receipt and receipt.get('context') == gate['context'] and receipt.get('review') == gate['review'] and receipt.get('evidence') == gate['evidence']:
                return dict(result, ok=True, next_skill=None, reason='All delivery gates pass for the current candidate.', missing=[], context=gate['context'])
            return dict(result, ok=False, next_skill='vibe-verify', reason='Delivery gates pass; record with advance --delivery.', missing=['delivery advancement'])
        except Missing as exc:
            route = exc.route or 'build'
            return dict(result, ok=False, next_skill=ROUTES.get(route, 'vibe-review' if route == 'review' else None), reason='Workflow needs attention before continuing.',
                        missing=exc.messages, inspection_required=(route == 'inspect'))

    def write_atomic(self, value, expected_raw, verify=None):
        parent = self.state_path.parent
        parent.mkdir(parents=True, exist_ok=True)
        lock = parent / 'state.lock'
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError as exc:
            raise Missing('state.lock exists; inspect another writer or interrupted update before retrying', 'inspect') from exc
        temp_name = None
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                handle.write(json.dumps({'pid': os.getpid(), 'created_at': now()}))
            actual = self.state_path.read_bytes() if self.state_path.exists() else None
            if actual != expected_raw:
                raise Conflict('state changed since it was read')
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='\n', dir=parent,
                                             prefix='state-', suffix='.tmp', delete=False) as handle:
                temp_name = handle.name
                json.dump(value, handle, ensure_ascii=False, indent=2)
                handle.write('\n')
                handle.flush()
                os.fsync(handle.fileno())
            if verify is not None:
                verify()
            actual = self.state_path.read_bytes() if self.state_path.exists() else None
            if actual != expected_raw:
                raise Conflict('state changed before atomic replacement')
            os.replace(temp_name, self.state_path)
            temp_name = None
        finally:
            if temp_name is not None:
                Path(temp_name).unlink(missing_ok=True)
            lock.unlink(missing_ok=True)

def initial_state():
    return {'schema_version': VERSION, 'revision': 0, 'contracts': {}, 'confirmations': [],
            'evidence': [], 'reviews': [], 'task_passes': [], 'delivery': None,
            'active_operations': [], 'reroute': None}

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', default='.', help='existing project root (default: current directory)')
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('init', 'snapshot', 'status', 'diagnose', 'impact'):
        commands.add_parser(name)
    registration = commands.add_parser('register')
    registration.add_argument('--manifest', required=True, help='immutable project-relative JSON manifest')
    registration.add_argument('--expect-revision', type=int, required=True)
    for name in ('check', 'advance'):
        cmd = commands.add_parser(name)
        scope = cmd.add_mutually_exclusive_group(required=True)
        scope.add_argument('--task')
        scope.add_argument('--delivery', action='store_true')
        if name == 'advance':
            cmd.add_argument('--expect-revision', type=int, required=True)
    args = parser.parse_args(argv)
    try:
        project = Project(args.project)
        exists = project.load(recovery=args.command in ('register', 'snapshot', 'diagnose'))
        if args.command == 'init':
            if exists:
                raise Missing('state already exists; use status to resume, do not reinitialize')
            project.write_atomic(initial_state(), None)
            output = {'ok': True, 'revision': 0, 'next_skill': 'vibe-interview', 'inspection_required': True}
        elif args.command == 'register':
            output = project.register(args.manifest, args.expect_revision)
        elif args.command == 'diagnose':
            output = project.diagnose()
        elif args.command == 'impact':
            output = project.impact()
        elif args.command == 'status':
            output = project.status()
        elif args.command == 'snapshot':
            snapshot = None
            with project.inspect('snapshot.source'):
                snapshot = project.source()
            ctx = {'source': snapshot['source'] if snapshot else None}
            for name in ('requirements', 'design', 'plan'):
                ctx[name] = None
                if project.state and name in project.state['contracts']:
                    with project.inspect('snapshot.' + name):
                        project.contract(name)
                        ctx[name] = project.state['contracts'][name]['sha256']
            output = {'ok': snapshot is not None,
                      'context': ctx, 'files': snapshot['files'] if snapshot else [],
                      'policy': snapshot['policy'] if snapshot else None,
                      'diagnostics': project.diagnostics, 'pending_attempts': project.pending_attempts(),
                      'gate_eligible': not project.diagnostics and not project.pending_attempts() and all(x is not None for x in ctx.values())}
        else:
            if not exists:
                raise Missing('missing workflow state; inspect project and initialize first', 'requirements')
            if args.command == 'advance' and project.state['revision'] != args.expect_revision:
                raise Conflict('expected revision does not match current state')
            gate = project.check_task(args.task) if args.task else project.check_delivery()
            output = {'ok': True, 'scope': 'task' if args.task else 'delivery', 'gate': gate,
                      'revision': project.state['revision']}
            if args.command == 'advance':
                project.source_cache = None
                if project.source()['source'] != gate['context']['source']:
                    raise Conflict('project source changed while validating')
                fresh = Project(args.project)
                fresh.load()
                if fresh.current() != gate['context']:
                    raise Conflict('project contracts or source changed while validating')
                receipt = dict(gate, recorded_at=now())
                if args.task:
                    receipt['task_id'] = args.task
                    project.state['task_passes'].append(receipt)
                else:
                    project.state['delivery'] = receipt
                project.state['revision'] += 1
                project.state['next_skill'] = 'vibe-build' if args.task else None
                def verify_advance():
                    locked = Project(args.project)
                    locked.load()
                    locked_gate = locked.check_task(args.task) if args.task else locked.check_delivery()
                    if locked_gate != gate:
                        raise Conflict('project evidence or candidate changed before advancement')
                project.write_atomic(project.state, project.state_raw, verify=verify_advance)
                output['revision'] = project.state['revision']
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0 if output.get('ok') else 2
    except Missing as exc:
        print(json.dumps({'ok': False, 'error': 'gate_not_met', 'missing': exc.messages,
                          'next_skill': ROUTES.get(exc.route, 'vibe-review' if exc.route == 'review' else None),
                          'inspection_required': exc.route == 'inspect'}, ensure_ascii=False, indent=2))
        return 2
    except Conflict as exc:
        print(json.dumps({'ok': False, 'error': 'revision_conflict', 'message': str(exc)}, ensure_ascii=False))
        return 4
    except (Invalid, OSError, RecursionError) as exc:
        print(json.dumps({'ok': False, 'error': 'invalid_protocol', 'message': str(exc),
                          'next_skill': None, 'inspection_required': True}, ensure_ascii=False, indent=2))
        return 3

if __name__ == '__main__':
    utf8_stdio()
    sys.exit(main())
