#!/usr/bin/env python3
"""Thin six-skill router over the existing workflow and continuity kernels.

This module adds no state schema and grants no gate.  ``status`` is read-only;
``check`` and ``advance`` first require a current, readable continuity checkpoint
and then delegate the complete gate to workflow.py.
"""
import argparse
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if __name__ == "__main__":
    sys.dont_write_bytecode = True  # a CLI run must not leave __pycache__ in the installed skill
import continuity
import workflow

REQUIRED_READ_FIRST = (
    "docs/PRD.md", "docs/DESIGN.md", "docs/PLAN.md", "docs/STATUS.md",
    "AGENTS.md", "README.md",
)
SKILL_MAP = {
    "vibe-interview": "grill", "vibe-design": "design", "vibe-plan": "plan",
    "vibe-build": "build", "vibe-review": "review", "vibe-verify": "review",
}
STAGE_MAP = {"requirements": "grill", "design": "design", "plan": "plan",
             "build": "build", "verify": "review"}

def _mapped(skill, scope=None):
    if skill is None:
        return None
    output = {"skill": SKILL_MAP.get(skill, skill)}
    if skill == "vibe-verify" or scope == "full":
        output["scope"] = "full"
    return output

def _route(inspection):
    workflow_observation = inspection.get("workflow") or {}
    status = workflow_observation.get("status") or {}
    skill = status.get("next_skill")
    checkpoint = inspection.get("checkpoint") or {}
    route = _mapped(skill)
    if route is None and not (status.get("ok") and inspection.get("ok")) and checkpoint.get("stage") in STAGE_MAP:
        route = {"skill": STAGE_MAP[checkpoint["stage"]]}
        if checkpoint["stage"] == "verify":
            route["scope"] = "full"
    return route

def _workflow_status(root):
    project = workflow.Project(root)
    if not project.state_path.exists():
        return project.status(), project
    try:
        project.load(recovery=True)
        return project.status(), project
    except (workflow.Invalid, workflow.Missing, OSError, RecursionError, KeyError, TypeError) as exc:
        return {"ok": False, "next_skill": None, "reason": "workflow inspection failed",
                "missing": [str(exc)], "inspection_required": True}, project

def observe(root):
    """Return continuity.show_command output, retaining raw workflow status."""
    try:
        return continuity.show_command(root)
    except (workflow.Invalid, workflow.Missing, OSError, RecursionError, KeyError, TypeError) as exc:
        status, project = _workflow_status(root)
        return {"ok": False, "error": "invalid_continuity", "missing": [str(exc)],
                "checkpoint": None, "mismatches": [], "workflow": {
                    "status": status, "diagnostics": list(project.diagnostics),
                    "revision": project.state.get("revision") if project.state else None,
                    "active_operations": list(project.state.get("active_operations", [])) if project.state else [],
                }, "active_operations": [], "inspection_required": True}

def _required_refs(inspection):
    checkpoint = inspection.get("checkpoint")
    if not isinstance(checkpoint, dict):
        return list(REQUIRED_READ_FIRST)
    paths = {ref.get("path") for ref in checkpoint.get("read_first", []) if isinstance(ref, dict)}
    return [path for path in REQUIRED_READ_FIRST if path not in paths]

def preflight(root):
    inspection = observe(root)
    missing = _required_refs(inspection)
    if not inspection.get("ok"):
        reasons = list(inspection.get("missing", [])) or ["continuity requires inspection before a gate"]
        if inspection.get("mismatches"):
            reasons.append("continuity read_first references changed")
        reasons.extend("checkpoint read_first is missing " + path for path in missing)
        inspection = dict(inspection)
        inspection["preflight_missing"] = reasons
        return False, inspection, reasons
    if missing:
        reasons = ["checkpoint read_first is missing " + path for path in missing]
        inspection = dict(inspection)
        inspection["preflight_missing"] = reasons
        return False, inspection, reasons
    return True, inspection, []

def _not_ready(inspection, reasons):
    status = (inspection.get("workflow") or {}).get("status") or {}
    result = {"ok": False, "error": "continuity_not_ready", "missing": reasons,
              "workflow": status, "continuity": inspection, "inspection_required": True}
    route = _route(inspection)
    if route:
        result["next_skill"] = route["skill"]
        if "scope" in route:
            result["scope"] = route["scope"]
    return result

def _delegate(root, command, task, expect_revision=None, checkpoint_raw=None):
    args = ["--project", str(root), command, "--delivery" if task is None else "--task"]
    if task is not None:
        args.append(task)
    if command == "advance":
        args.extend(["--expect-revision", str(expect_revision)])
    # Extend only the kernel's existing locked verify callback; no second lock/state.
    original_project = workflow.Project
    class CheckedProject(original_project):
        def write_atomic(self, value, expected_raw, verify=None):
            def verify_checkpoint():
                if verify is not None:
                    verify()
                ready, _, _ = preflight(root)
                if not ready or continuity.load_checkpoint(root)[1] != checkpoint_raw:
                    raise workflow.Conflict("continuity or working documents changed before advancement")
            return super().write_atomic(value, expected_raw, verify_checkpoint)
    stream = io.StringIO()
    try:
        workflow.Project = CheckedProject
        with redirect_stdout(stream):
            code = workflow.main(args)
    finally:
        workflow.Project = original_project
    raw = stream.getvalue().strip()
    return code, json.loads(raw) if raw else {"ok": False, "error": "kernel produced no JSON"}

def run(root, command, task=None, expect_revision=None):
    checkpoint_raw = continuity.load_checkpoint(root)[1]
    ready, inspection, reasons = preflight(root)
    if not ready:
        return 2, _not_ready(inspection, reasons)
    if continuity.load_checkpoint(root)[1] != checkpoint_raw:
        return 4, {"ok": False, "error": "revision_conflict", "message": "continuity changed during preflight"}
    code, kernel = _delegate(root, command, task, expect_revision, checkpoint_raw)
    result = dict(kernel)
    result["workflow"] = kernel
    result["continuity"] = inspection
    route = _mapped(kernel.get("next_skill"), "full" if kernel.get("next_skill") == "vibe-verify" else None)
    if route:
        result["next_skill"] = route["skill"]
        if "scope" in route:
            result["scope"] = route["scope"]
    return code, result

def status(root):
    ready, inspection, reasons = preflight(root)
    if not ready:
        return 2, _not_ready(inspection, reasons)
    workflow_status = (inspection.get("workflow") or {}).get("status") or {}
    result = {"ok": bool(inspection.get("ok") and workflow_status.get("ok")),
              "workflow": workflow_status, "continuity": inspection}
    route = _route(inspection)
    if route:
        result["next_skill"] = route["skill"]
        if "scope" in route:
            result["scope"] = route["scope"]
    return 0 if result["ok"] else 2, result

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default=".", help="existing project root (default: current directory)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    for name in ("check", "advance"):
        cmd = commands.add_parser(name)
        scope = cmd.add_mutually_exclusive_group(required=True)
        scope.add_argument("--task")
        scope.add_argument("--delivery", action="store_true")
        if name == "advance":
            cmd.add_argument("--expect-revision", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        root = Path(args.project).resolve()
        workflow.need(root.is_dir(), "project root must exist and be a directory")
        if args.command == "status":
            code, result = status(root)
        else:
            code, result = run(root, args.command, args.task, getattr(args, "expect_revision", None))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return code
    except (workflow.Invalid, OSError, RecursionError, KeyError, TypeError) as exc:
        print(json.dumps({"ok": False, "error": "invalid_protocol", "message": str(exc),
                          "inspection_required": True}, ensure_ascii=False, indent=2))
        return 3

if __name__ == "__main__":
    workflow.utf8_stdio()
    raise SystemExit(main())
