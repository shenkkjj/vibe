#!/usr/bin/env python3
"""Persist and inspect a portable, advisory Vibe working checkpoint.

This helper deliberately does not mutate workflow state or grant any gate.
The mutable checkpoint is one file under .vibe-flow/working; immutable contracts,
evidence and approvals remain governed by workflow.py.
"""
import argparse
import copy
import datetime as dt
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import sys
import tempfile

if __name__ == "__main__":
    sys.dont_write_bytecode = True  # a CLI run must not leave __pycache__ in the installed skill
sys.path.insert(0, str(Path(__file__).resolve().parent))
import workflow as wf

VERSION = 1
CHECKPOINT_REL = ".vibe-flow/working/checkpoint.json"
LOCK_REL = ".vibe-flow/state.lock"
DRAFTS_REL = ".vibe-flow/working/drafts"
STAGES = {"requirements", "design", "plan", "build", "verify"}
WAITING = {"none", "user", "resource"}
CORE_KEYS = {
    "schema_version", "revision", "stage", "step", "summary", "next_action",
    "read_first", "open_questions", "waiting_for", "task_id", "decisions",
    "completed", "updated_at", "observed_workflow_revision", "pending_cleanup",
}
INPUT_KEYS = {
    "stage", "step", "summary", "next_action", "read_first", "open_questions",
    "waiting_for", "task_id", "decisions", "completed",
}


def fail(message, route="inspect"):
    raise wf.Missing(message, route)


def safe_relative(root, value, label="path"):
    wf.text(value, label)
    normalized = value.replace("\\", "/")
    pure = PurePosixPath(normalized)
    wf.need(not pure.is_absolute() and not PureWindowsPath(normalized).drive,
            label + " must be project-relative")
    wf.need(".." not in pure.parts and "\x00" not in normalized,
            label + " must stay inside the project")
    path = (root / normalized).resolve()
    wf.need(path != root and path.is_relative_to(root), label + " escapes project root")
    return path


def rel(root, path):
    return path.relative_to(root).as_posix()


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def digest_file(path):
    return wf.sha(path.read_bytes())


def ensure_regular(path, label, allow_missing=False):
    if not path.exists():
        if allow_missing:
            return
        wf.need(False, label + " does not exist")
    wf.need(not path.is_symlink(), label + " cannot be a symlink")
    if hasattr(path, "is_junction"):
        wf.need(not path.is_junction(), label + " cannot be a junction")
    wf.need(path.is_file(), label + " must be a regular file")


def read_json(path, label):
    ensure_regular(path, label)
    return wf.parse_json(path.read_bytes(), label)


def checkpoint_path(root):
    path = safe_relative(root, CHECKPOINT_REL, "checkpoint path")
    wf.need(path == root / ".vibe-flow" / "working" / "checkpoint.json",
            "checkpoint path is not canonical")
    return path


def load_checkpoint(root, allow_missing=True):
    path = checkpoint_path(root)
    if not path.exists():
        if allow_missing:
            return path, None, None
        fail("working checkpoint is missing", "inspect")
    raw = path.read_bytes()
    data = wf.parse_json(raw, CHECKPOINT_REL)
    validate_checkpoint(data)
    return path, raw, data


def validate_checkpoint(data):
    wf.need(set(data).issubset(CORE_KEYS), "checkpoint contains unknown fields")
    wf.need(data.get("schema_version") == VERSION, "unsupported checkpoint schema_version")
    wf.need(type(data.get("revision")) is int and data["revision"] >= 0,
            "checkpoint.revision must be a nonnegative integer")
    wf.need(data.get("stage") in STAGES, "checkpoint.stage is invalid")
    for key in ("step", "summary", "next_action"):
        wf.text(data.get(key), "checkpoint." + key)
    rows = data.get("read_first")
    wf.need(isinstance(rows, list), "checkpoint.read_first must be an array")
    seen = set()
    for ref in rows:
        wf.mapping(ref, "checkpoint.read_first entry")
        wf.need(set(ref) == {"path", "sha256"}, "checkpoint.read_first entry requires path and sha256")
        wf.text(ref.get("path"), "checkpoint.read_first.path")
        wf.hash_value(ref.get("sha256"), "checkpoint.read_first.sha256")
        wf.need(ref["path"] not in seen, "checkpoint.read_first contains duplicate paths")
        seen.add(ref["path"])
    for key in ("open_questions", "decisions", "completed"):
        rows = data.get(key, [])
        wf.need(isinstance(rows, list) and all(isinstance(x, str) and x.strip() for x in rows),
                "checkpoint." + key + " must be nonempty strings")
    wf.need(data.get("waiting_for") in WAITING, "checkpoint.waiting_for is invalid")
    if "task_id" in data:
        wf.text(data.get("task_id"), "checkpoint.task_id")
    wf.timestamp(data.get("updated_at"), "checkpoint.updated_at")
    ow = data.get("observed_workflow_revision")
    wf.need(ow is None or (type(ow) is int and ow >= 0),
            "checkpoint.observed_workflow_revision must be null or nonnegative integer")
    pending = data.get("pending_cleanup")
    if pending is not None:
        wf.mapping(pending, "checkpoint.pending_cleanup")
        wf.need(set(pending).issubset({"files", "reason", "queued_at"}),
                "checkpoint.pending_cleanup contains unknown fields")
        wf.text(pending.get("reason"), "checkpoint.pending_cleanup.reason")
        wf.timestamp(pending.get("queued_at"), "checkpoint.pending_cleanup.queued_at")
        files = pending.get("files")
        wf.need(isinstance(files, list) and bool(files), "checkpoint.pending_cleanup.files must be nonempty")
        for ref in files:
            wf.mapping(ref, "checkpoint.pending_cleanup file")
            wf.need(set(ref) == {"path", "sha256"}, "pending cleanup file requires path and sha256")
            wf.text(ref.get("path"), "pending cleanup.path")
            wf.hash_value(ref.get("sha256"), "pending cleanup.sha256")
    return data


def read_input(root, relative):
    path = safe_relative(root, relative, "checkpoint input")
    wf.need(path.suffix.lower() == ".json", "checkpoint input must be JSON")
    obj = read_json(path, "checkpoint input")
    wf.need(set(obj).issubset(INPUT_KEYS), "checkpoint input contains unknown fields")
    for key in ("stage", "step", "summary", "next_action"):
        wf.text(obj.get(key), "input." + key)
    wf.need(obj["stage"] in STAGES, "input.stage is invalid")
    wf.need(obj.get("waiting_for") in WAITING, "input.waiting_for is invalid")
    rows = obj.get("read_first", [])
    wf.need(isinstance(rows, list), "input.read_first must be an array")
    refs = []
    seen = set()
    for value in rows:
        path = safe_relative(root, value, "input.read_first entry")
        wf.need(path.is_file() and not path.is_symlink(), "input.read_first entry does not exist: " + value)
        value = rel(root, path)
        wf.need(value not in seen, "input.read_first contains duplicate paths")
        seen.add(value)
        refs.append({"path": value, "sha256": digest_file(path)})
    for key in ("open_questions", "decisions", "completed"):
        rows = obj.get(key, [])
        wf.need(isinstance(rows, list) and all(isinstance(x, str) and x.strip() for x in rows),
                "input." + key + " must be nonempty strings")
    if "task_id" in obj:
        wf.text(obj.get("task_id"), "input.task_id")
    result = {"stage": obj["stage"], "step": obj["step"], "summary": obj["summary"],
              "next_action": obj["next_action"], "read_first": refs,
              "open_questions": list(obj.get("open_questions", [])),
              "waiting_for": obj["waiting_for"],
              "decisions": list(obj.get("decisions", [])),
              "completed": list(obj.get("completed", []))}
    if "task_id" in obj:
        result["task_id"] = obj["task_id"]
    return result


def lock_path(root):
    return safe_relative(root, LOCK_REL, "workflow lock")


def acquire_lock(root):
    path = lock_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        fail("state.lock exists; inspect another writer or interrupted update before retrying", "inspect")
    try:
        os.write(fd, json.dumps({"pid": os.getpid(), "created_at": now()}).encode("utf-8"))
    finally:
        os.close(fd)
    return path


def atomic_checkpoint(root, value, expected_raw):
    path = checkpoint_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    actual = path.read_bytes() if path.exists() else None
    if actual != expected_raw:
        raise wf.Conflict("checkpoint changed since it was read")
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=path.parent, prefix=".checkpoint-", suffix=".tmp", delete=False) as stream:
            temp = Path(stream.name)
            raw = (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        actual = path.read_bytes() if path.exists() else None
        if actual != expected_raw:
            raise wf.Conflict("checkpoint changed before atomic replacement")
        os.replace(temp, path)
        temp = None
        return raw
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def workflow_observation(root):
    project = wf.Project(root)
    if not project.state_path.exists():
        return {"status": project.status(), "diagnostics": [], "revision": None, "active_operations": []}, project
    try:
        project.load(recovery=True)
    except (wf.Invalid, wf.Missing, OSError, RecursionError, KeyError, TypeError) as exc:
        return {"status": {"ok": False, "next_skill": None, "reason": "workflow inspection failed", "missing": [str(exc)], "inspection_required": True},
                "diagnostics": [{"kind": "invalid_protocol", "where": "workflow", "message": str(exc)}],
                "revision": None, "active_operations": []}, project
    try:
        status = project.status()
    except Exception as exc:
        status = {"ok": False, "next_skill": None, "reason": "workflow status failed", "missing": [str(exc)], "inspection_required": True}
    return {"status": status, "diagnostics": list(project.diagnostics),
            "revision": project.state.get("revision"), "active_operations": list(project.state.get("active_operations", []))}, project


def unregistered(root, project):
    result = {"manifests": [], "records": []}
    control = root / ".vibe-flow"
    regdir = control / "registrations"
    registered_manifests = set()
    if project.state is not None:
        for tx in project.state.get("transactions", []):
            if isinstance(tx, dict) and isinstance(tx.get("manifest"), dict):
                p = tx["manifest"].get("path")
                if isinstance(p, str):
                    registered_manifests.add(p.replace("\\", "/"))
    if regdir.is_dir():
        for path in sorted(regdir.glob("*.json")):
            item = path.relative_to(root).as_posix()
            if item not in registered_manifests:
                result["manifests"].append(item)
    for kind in ("confirmations", "evidence", "reviews"):
        directory = control / kind
        registered = set()
        if project.state is not None:
            for ref in project.state.get(kind, []):
                if isinstance(ref, dict) and isinstance(ref.get("path"), str):
                    registered.add(ref["path"].replace("\\", "/"))
            if kind == "reviews":
                for attempt in project.state.get("review_attempts", []):
                    raw = attempt.get("raw") if isinstance(attempt, dict) else None
                    if isinstance(raw, dict) and isinstance(raw.get("path"), str):
                        registered.add(raw["path"].replace("\\", "/"))
        if directory.is_dir():
            for path in sorted(directory.glob("*.json")):
                item = path.relative_to(root).as_posix()
                if item not in registered:
                    result["records"].append(item)
    return result


def state_path_references(root, project):
    """Follow registered JSON references far enough to protect legacy draft bindings."""
    refs, visited = set(), set()
    def walk(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key == "path" and isinstance(item, str):
                    try:
                        relative = rel(root, safe_relative(root, item, "state reference"))
                        refs.add(relative)
                        path = root / relative
                        if path.suffix.lower() == ".json" and path.is_file() and relative not in visited:
                            visited.add(relative)
                            try: walk(wf.parse_json(path.read_bytes(), "registered reference"))
                            except (wf.Invalid, OSError): pass
                    except Exception: pass
                walk(item)
        elif isinstance(value, list):
            for item in value: walk(item)
    if project.state is not None: walk(project.state)
    return refs

def safe_protected(root, project, targets=()):
    if project.state is None:
        return set()
    referenced = state_path_references(root, project)
    target_refs = {rel(root, path) for path in targets}
    if referenced.intersection(target_refs):
        return {path for path in targets if rel(root, path) in referenced}
    try:
        return project.protected_archive_paths()
    except Exception as exc:
        # A malformed legacy binding is still a deletion blocker only when it names a target.
        raise wf.Invalid("cannot determine protected workflow references; inspect protocol before deleting drafts: " + str(exc))


def draft_target(root, value):
    path = safe_relative(root, value, "discard path")
    drafts = safe_relative(root, DRAFTS_REL, "draft directory")
    wf.need(path != drafts and path.is_relative_to(drafts),
            "discard path must be an explicit file under .vibe-flow/working/drafts")
    ensure_regular(path, "discard path")
    wf.need(path.stat().st_nlink == 1, "discard path must not be a hard link")
    return path


def checkpoint_refs_for(paths, checkpoint):
    by_path = {item["path"]: item for item in checkpoint.get("read_first", [])}
    refs = []
    for path in paths:
        value = path.relative_to(path.parents[3]).as_posix() if False else None
    return by_path


def discard_refs(root, paths, checkpoint, project):
    protected = safe_protected(root, project, paths)
    refs = []
    read_map = {item["path"]: item for item in checkpoint.get("read_first", [])}
    for path in paths:
        value = rel(root, path)
        for protected_path in protected:
            try:
                if path == protected_path or path.samefile(protected_path):
                    raise wf.Invalid("discard path is a protected workflow reference: " + value)
            except FileNotFoundError:
                pass
        current = digest_file(path)
        previous = read_map.get(value)
        if previous is not None and previous["sha256"] != current:
            fail("draft changed since checkpoint saved; inspect before deleting: " + value, "inspect")
        refs.append({"path": value, "sha256": current})
    return refs


def checkpoint_for_save(root, input_path, expected_revision):
    current_path, current_raw, current = load_checkpoint(root, allow_missing=True)
    # Validate the requested new payload before reporting a stale writer conflict.
    # A malformed input should never look like a normal retry condition.
    payload = read_input(root, input_path)
    current_revision = current["revision"] if current else 0
    if expected_revision != current_revision:
        raise wf.Conflict("expected checkpoint revision does not match current revision")
    if current and current.get("pending_cleanup") is not None:
        fail("pending draft cleanup must be resumed before saving a new checkpoint", "inspect")
    workflow, _ = workflow_observation(root)
    out = {"schema_version": VERSION, "revision": current_revision + 1, **payload,
           "updated_at": now(), "observed_workflow_revision": workflow.get("revision"),
           "pending_cleanup": None}
    validate_checkpoint(out)
    return current_path, current_raw, current, out


def save_command(root, input_path, expected_revision):
    lock = acquire_lock(root)
    try:
        _, current_raw, _, out = checkpoint_for_save(root, input_path, expected_revision)
        raw = atomic_checkpoint(root, out, current_raw)
    finally:
        lock.unlink(missing_ok=True)
    return {"ok": True, "advisory_only": True, "revision": out["revision"], "checkpoint": out}


def show_command(root):
    path, raw, checkpoint = load_checkpoint(root, allow_missing=True)
    workflow, project = workflow_observation(root)
    if checkpoint is None:
        unreg = unregistered(root, project)
        return {"ok": False, "advisory_only": True, "error": "not_ready",
                "recoverable": True, "missing": ["working checkpoint is missing"],
                "checkpoint": None, "mismatches": [], "workflow": workflow,
                "active_operations": workflow["active_operations"], "unregistered": unreg,
                "inspection_required": False}
    mismatches = []
    for reference in checkpoint["read_first"]:
        try:
            target = safe_relative(root, reference["path"], "checkpoint.read_first.path")
            if not target.is_file() or target.is_symlink() or digest_file(target) != reference["sha256"]:
                actual = digest_file(target) if target.is_file() and not target.is_symlink() else None
                mismatches.append({"path": reference["path"], "expected_sha256": reference["sha256"], "actual_sha256": actual})
        except Exception as exc:
            mismatches.append({"path": reference["path"], "expected_sha256": reference["sha256"], "actual_sha256": None, "error": str(exc)})
    unreg = unregistered(root, project)
    pending = checkpoint.get("pending_cleanup")
    issues = list(mismatches)
    if pending:
        issues.append({"kind": "pending_cleanup", "files": pending["files"], "reason": pending["reason"]})
    if workflow["diagnostics"] or unreg["manifests"] or unreg["records"]:
        issues.append({"kind": "workflow_inspection", "diagnostics": workflow["diagnostics"], "unregistered": unreg})
    if workflow["active_operations"]:
        issues.append({"kind": "active_operations", "operations": workflow["active_operations"]})
    return {"ok": not issues, "advisory_only": True, "checkpoint": checkpoint,
            "mismatches": mismatches, "workflow": workflow,
            "active_operations": workflow["active_operations"], "unregistered": unreg,
            "pending_cleanup": pending, "inspection_required": bool(issues)}


def _queue_cleanup(root, current_raw, current, refs, reason):
    next_checkpoint = copy.deepcopy(current)
    next_checkpoint["revision"] += 1
    targets = {item["path"] for item in refs}
    next_checkpoint["read_first"] = [item for item in current["read_first"] if item["path"] not in targets]
    # This marks a resumable intent only. Do not say files were discarded until unlink succeeds.
    next_checkpoint["pending_cleanup"] = {"files": refs, "reason": reason, "queued_at": now()}
    next_checkpoint["updated_at"] = now()
    validate_checkpoint(next_checkpoint)
    return atomic_checkpoint(root, next_checkpoint, current_raw), next_checkpoint


def _finish_cleanup(root, expected_raw, current, pending):
    next_checkpoint = copy.deepcopy(current)
    next_checkpoint["revision"] += 1
    next_checkpoint["pending_cleanup"] = None
    decisions = list(next_checkpoint.get("decisions", []))
    for item in pending["files"]:
        decisions.append("discarded " + item["path"] + ": " + pending["reason"])
    next_checkpoint["decisions"] = decisions[-100:]
    next_checkpoint["updated_at"] = now()
    validate_checkpoint(next_checkpoint)
    return atomic_checkpoint(root, next_checkpoint, expected_raw), next_checkpoint


def discard_command(root, values, reason, expected_revision):
    wf.text(reason, "discard.reason")
    # Validate only the requested location before reading a pending cleanup: an exact retry
    # may include files that a prior interrupted attempt already removed.
    requested_paths, seen = [], set()
    drafts = safe_relative(root, DRAFTS_REL, "draft directory")
    for value in values:
        path = safe_relative(root, value, "discard path")
        wf.need(path != drafts and path.is_relative_to(drafts),
                "discard path must be an explicit file under .vibe-flow/working/drafts")
        key = os.path.normcase(str(path))
        wf.need(key not in seen, "discard paths contain duplicates")
        seen.add(key); requested_paths.append(path)
    wf.need(requested_paths, "discard requires at least one --path")
    lock = acquire_lock(root)
    try:
        _, raw, current = load_checkpoint(root, allow_missing=False)
        if current["revision"] != expected_revision:
            raise wf.Conflict("expected checkpoint revision does not match current revision")
        project_info, project = workflow_observation(root)
        if project_info["diagnostics"]:
            fail("cannot safely determine workflow references before deleting drafts", "inspect")
        pending = current.get("pending_cleanup")
        if pending is not None:
            requested = sorted(rel(root, path) for path in requested_paths)
            existing = sorted(item["path"] for item in pending["files"])
            wf.need(requested == existing and reason == pending["reason"],
                    "a different cleanup is already pending; resume it with the exact paths and reason")
            refs = list(pending["files"])
            queued_raw = raw
            queued = current
        else:
            paths = [draft_target(root, value) for value in values]
            refs = discard_refs(root, paths, current, project)
            _, queued = _queue_cleanup(root, raw, current, refs, reason)
    finally:
        lock.unlink(missing_ok=True)
    # Do not hold state.lock while unlinking. Pending cleanup blocks new saves.
    failures = []
    for ref in refs:
        target = safe_relative(root, ref["path"], "pending cleanup path")
        if not target.exists():
            continue
        try:
            ensure_regular(target, "pending cleanup path")
            if digest_file(target) != ref["sha256"]:
                fail("draft changed while cleanup was pending: " + ref["path"], "inspect")
            target.unlink()
        except wf.Conflict:
            raise
        except Exception as exc:
            failures.append({"path": ref["path"], "error": str(exc)})
            break
    if failures:
        return {"ok": False, "advisory_only": True, "error": "cleanup_pending", "pending": queued["pending_cleanup"],
                "revision": queued["revision"], "deleted": [ref["path"] for ref in refs if not (root / ref["path"]).exists()],
                "failures": failures, "resume_with": {"paths": [ref["path"] for ref in refs], "reason": reason,
                                                      "expect_revision": queued["revision"]}}
    lock = acquire_lock(root)
    try:
        _, finish_raw, finish = load_checkpoint(root, allow_missing=False)
        wf.need(finish["revision"] == queued["revision"] and finish.get("pending_cleanup") == queued.get("pending_cleanup"),
                "checkpoint changed while cleanup was running; inspect before finalizing")
        raw, final = _finish_cleanup(root, finish_raw, finish, finish["pending_cleanup"])
    finally:
        lock.unlink(missing_ok=True)
    return {"ok": True, "advisory_only": True, "revision": final["revision"],
            "deleted": [ref["path"] for ref in refs], "checkpoint": final}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default=".")
    commands = parser.add_subparsers(dest="command", required=True)
    save = commands.add_parser("save")
    save.add_argument("--input", required=True)
    save.add_argument("--expect-revision", type=int, required=True)
    show = commands.add_parser("show")
    discard = commands.add_parser("discard")
    discard.add_argument("--path", action="append", required=True)
    discard.add_argument("--reason", required=True)
    discard.add_argument("--expect-revision", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        root = Path(args.project).resolve()
        wf.need(root.is_dir(), "project root must exist and be a directory")
        if args.command == "save":
            out = save_command(root, args.input, args.expect_revision)
        elif args.command == "show":
            out = show_command(root)
        else:
            out = discard_command(root, args.path, args.reason, args.expect_revision)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        if args.command == "show" and not out.get("ok"):
            return 2
        if args.command == "discard" and not out.get("ok"):
            return 2
        return 0
    except wf.Missing as exc:
        print(json.dumps({"ok": False, "error": "not_ready", "missing": exc.messages,
                          "next_skill": wf.ROUTES.get(exc.route), "inspection_required": exc.route == "inspect"}, ensure_ascii=False, indent=2))
        return 2
    except wf.Conflict as exc:
        print(json.dumps({"ok": False, "error": "concurrent_change", "message": str(exc), "inspection_required": True}, ensure_ascii=False, indent=2))
        return 4
    except (wf.Invalid, OSError, RecursionError, KeyError, TypeError) as exc:
        print(json.dumps({"ok": False, "error": "invalid_checkpoint_or_protocol", "message": str(exc), "inspection_required": True}, ensure_ascii=False, indent=2))
        return 3


if __name__ == "__main__":
    wf.utf8_stdio()
    raise SystemExit(main())

