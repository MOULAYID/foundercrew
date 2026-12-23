"""Command-line interface for FounderCrew.

    foundercrew [--home DIR] init [--crew marketing]
    foundercrew crew list | crew show <name>
    foundercrew employees
    foundercrew run "<goal>" [--crew X] [--input PATH ...] [--approve-all]
    foundercrew tasks | task <code>
    foundercrew export <code> [--output-dir PATH] [--include-inputs]
    foundercrew resume <code>
    foundercrew approve <code> [--step id] | reject <code> [--step id]
    foundercrew serve [--port 8765]
    foundercrew mcp
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from io import TextIOWrapper
from pathlib import Path

from . import __version__
from .engine import Engine
from .export import export_run
from .loading import load_crews, load_employees, resolve_home, validate_home
from .providers import ProviderError, get_provider
from .store import Store

_STATUS_ICON = {
    "completed": "✓",
    "running": "▶",
    "pending": "·",
    "awaiting_approval": "⏸",
    "waiting_approval": "⏸",
    "failed": "✗",
    "rejected": "✗",
}


# --------------------------------------------------------------------------
# init
# --------------------------------------------------------------------------

def _copy_tree_no_overwrite(source: Path, dest: Path) -> tuple[int, int]:
    """Copy files from *source* to *dest*, never overwriting. Returns
    (copied, skipped) file counts."""
    copied = skipped = 0
    if not source.is_dir():
        return copied, skipped
    for path in sorted(source.rglob("*")):
        if path.is_dir() or path.name.startswith("."):
            continue
        target = dest / path.relative_to(source)
        if target.exists():
            skipped += 1
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        copied += 1
    return copied, skipped


def cmd_init(args: argparse.Namespace, home: Path) -> int:
    templates = Path(__file__).parent / "templates"
    home.mkdir(parents=True, exist_ok=True)
    (home / "employees").mkdir(exist_ok=True)
    (home / "crews").mkdir(exist_ok=True)
    (home / "data").mkdir(exist_ok=True)

    copied = skipped = 0
    crew_template = templates / "crews" / f"{args.crew}.json"
    if crew_template.is_file():
        # Scaffold just the chosen crew plus the employees it needs.
        try:
            crew_data = json.loads(crew_template.read_text(encoding="utf-8"))
            handles = {crew_data.get("manager"), *(crew_data.get("members") or [])}
        except (OSError, json.JSONDecodeError):
            handles = set()
        dest = home / "crews" / crew_template.name
        if dest.exists():
            skipped += 1
        else:
            shutil.copy2(crew_template, dest)
            copied += 1
        for handle in sorted(h for h in handles if h):
            c, s = _copy_tree_no_overwrite(
                templates / "employees" / handle, home / "employees" / handle)
            copied += c
            skipped += s
    else:
        # No template for that crew name: copy whatever templates exist.
        for sub in ("employees", "crews"):
            c, s = _copy_tree_no_overwrite(templates / sub, home / sub)
            copied += c
            skipped += s

    tasks_file = home / "data" / "tasks.json"
    if not tasks_file.exists():
        tasks_file.write_text(
            json.dumps({"counter": 0, "tasks": []}, indent=2) + "\n",
            encoding="utf-8")

    print(f"FounderCrew home: {home}")
    if copied or skipped:
        print(f"Templates: {copied} file(s) copied, {skipped} existing file(s) kept.")
    else:
        print("No bundled templates found — ensured employees/, crews/, data/ exist.")
        print("Add employees/<handle>/IDENTITY.md and crews/<name>.json to get started.")

    errors = validate_home(home)
    if errors:
        print("\nHeads up — this home is not runnable yet:")
        for error in errors:
            print(f"  - {error}")

    print("\nNext steps:")
    print("  foundercrew employees")
    print(f'  foundercrew run "your first goal" --crew {args.crew}')
    print("  foundercrew serve            # dashboard on http://localhost:8765")
    print("\nDemo mode runs offline with no API key. For real work set "
          "ANTHROPIC_API_KEY or FOUNDERCREW_API_KEY.")
    return 0


# --------------------------------------------------------------------------
# Read-only listings
# --------------------------------------------------------------------------

def cmd_crew_list(args: argparse.Namespace, home: Path) -> int:
    crews = load_crews(home)
    if not crews:
        print(f"No crews in {home}. Run `foundercrew init` to scaffold one.")
        return 1
    for crew in crews.values():
        print(f"{crew.name} — {crew.description or '(no description)'}")
        print(f"    manager: @{crew.manager}   members: "
              + ", ".join(f"@{m}" for m in crew.members)
              + f"   steps: {len(crew.steps)}")
    return 0


def cmd_crew_show(args: argparse.Namespace, home: Path) -> int:
    crews = load_crews(home)
    crew = crews.get(args.name)
    if crew is None:
        available = ", ".join(sorted(crews)) or "none"
        print(f"Error: crew '{args.name}' not found (available: {available})",
              file=sys.stderr)
        return 1
    employees = load_employees(home)
    print(f"{crew.name} — {crew.description}")
    print(f"Manager: @{crew.manager}")
    print("Members:")
    for handle in crew.members:
        employee = employees.get(handle)
        label = f"{employee.name} — {employee.role}" if employee else "(missing!)"
        print(f"  @{handle}  {label}")
    print("Steps:")
    for index, step in enumerate(crew.steps, 1):
        deps = step.get("depends_on") or []
        gate = "  [needs approval]" if step.get("requires_approval") else ""
        after = f"  (after: {', '.join(deps)})" if deps else ""
        print(f"  {index}. {step.get('id')} — {step.get('title')} "
              f"(@{step.get('owner')}){after}{gate}")
        if step.get("instruction"):
            print(f"       {step['instruction']}")
    return 0


def cmd_employees(args: argparse.Namespace, home: Path) -> int:
    employees = load_employees(home)
    if not employees:
        print(f"No employees in {home}. Run `foundercrew init` to scaffold some.")
        return 1
    for employee in employees.values():
        skills = f"  skills: {', '.join(sorted(employee.skills))}" \
            if employee.skills else ""
        print(f"@{employee.handle}  {employee.name} — {employee.role}{skills}")
    return 0


def cmd_tasks(args: argparse.Namespace, home: Path) -> int:
    tasks = Store(home).list()
    if not tasks:
        print('No tasks yet. Try: foundercrew run "your first goal"')
        return 0
    for task in tasks:
        icon = _STATUS_ICON.get(task.get("status", ""), "·")
        goal = " ".join(str(task.get("goal", "")).split())
        if len(goal) > 64:
            goal = goal[:63].rstrip() + "…"
        cost = (task.get("totals") or {}).get("cost_usd", 0.0)
        print(f"{icon} {task.get('code')}  {task.get('status'):<17} "
              f"{task.get('crew', ''):<12} ${cost:.4f}  {goal}")
    return 0


def _print_attempts(attempts: list[dict]) -> None:
    for number, attempt in enumerate(attempts, 1):
        counts = [str(attempt[key]) if attempt[key] is not None else "unknown"
                  for key in ("input_tokens", "output_tokens")]
        cost = attempt["cost_usd"]
        cost_text = f"${cost:.6f}" if cost is not None else "unknown"
        token_note = " (includes estimates)" if attempt.get("tokens_estimated") else ""
        model = f"/{attempt['model']}" if attempt["model"] else ""
        print(f"  Attempt {number} [{attempt['status']}] "
              f"{attempt['provider']}{model} — "
              f"{counts[0]} in / {counts[1]} out{token_note}   "
              f"Estimated cost: {cost_text}")


def cmd_task(args: argparse.Namespace, home: Path) -> int:
    task = Store(home).get(args.code)
    if task is None:
        print(f"Error: task '{args.code}' not found", file=sys.stderr)
        return 1
    print(f"{task['code']} — {task['goal']}")
    print(f"Crew: {task['crew']}   Status: {task['status']}   "
          f"Created: {task.get('created_at', '')}")
    if task.get("inputs"):
        print("Inputs: " + ", ".join(json.dumps(item["name"], ensure_ascii=False)
                                    for item in task["inputs"]))
    totals = task.get("totals") or {}
    print(f"Recorded tokens: {totals.get('input_tokens', 0)} in / "
          f"{totals.get('output_tokens', 0)} out   "
          f"Estimated cost: ${totals.get('cost_usd', 0.0):.6f}")
    planning = task.get("planning")
    if planning is None:
        print("Planning: usage history unavailable for this task.")
    else:
        source = {
            "demo": "demo template (no planning call)",
            "manager": "manager-generated plan",
            "fallback": "crew template fallback",
            "structured_template": "crew template (configured JSON outputs)",
        }[planning["source"]]
        print(f"Planning: {source}")
        _print_attempts(planning["attempts"])
    if task.get("error"):
        print(f"Error: {task['error']}")
    for step in task.get("steps", []):
        icon = _STATUS_ICON.get(step.get("status", ""), "·")
        gate = " [approval gate]" if step.get("requires_approval") else ""
        print(f"\n{icon} {step['id']} — {step['title']} (@{step['owner']}) "
              f"[{step['status']}]{gate}")
        _print_attempts(step.get("attempts", []))
        if step.get("output"):
            print(step["output"])
    if task.get("deliverable"):
        print("\n" + "=" * 60)
        print("DELIVERABLE")
        print("=" * 60)
        print(task["deliverable"])
    _print_waiting_hint(task)
    return 0


# --------------------------------------------------------------------------
# Running / approving
# --------------------------------------------------------------------------

def _progress_printer(event: str, payload: dict) -> None:
    task, step = payload.get("task") or {}, payload.get("step")
    if event == "task_created":
        print(f"{task.get('code')} — crew '{task.get('crew')}' on it: "
              f"{task.get('goal')}")
    elif event == "step_started" and step:
        by_id = {s["id"]: s for s in task.get("steps", [])}
        for dep_id in step.get("depends_on", []):
            dep = by_id.get(dep_id)
            if dep:
                print(f"    handoff @{dep['owner']} -> @{step['owner']} "
                      f"({dep['title']})")
        print(f"  ▶ @{step['owner']} — {step['title']}")
    elif event == "step_completed" and step:
        print(f"  ✓ @{step['owner']} — {step['title']} done")
    elif event == "step_retrying" and step:
        print(f"  ↻ @{step['owner']} — {step['title']} retrying after a temporary provider error")
    elif event == "step_failed" and step:
        print(f"  ✗ @{step['owner']} — {step['title']} failed")
    elif event == "waiting_approval" and step:
        print(f"  ⏸ @{step['owner']} — {step['title']} needs your approval")


def _print_waiting_hint(task: dict) -> None:
    if task.get("status") != "waiting_approval":
        return
    awaiting = next((s for s in task.get("steps", [])
                     if s.get("status") == "awaiting_approval"), None)
    step_part = f" --step {awaiting['id']}" if awaiting else ""
    print(f"\n⏸ {task['code']} is waiting for your approval"
          + (f" before '{awaiting['title']}' (@{awaiting['owner']})"
             if awaiting else "")
          + ".")
    print(f"  Approve:  foundercrew approve {task['code']}{step_part}")
    print(f"  Reject:   foundercrew reject {task['code']}{step_part}")


def _report_task(task: dict) -> int:
    if task.get("status") == "completed":
        print("\n" + "=" * 60)
        print(f"DELIVERABLE ({task['code']})")
        print("=" * 60)
        print(task.get("deliverable") or "(empty)")
        totals = task.get("totals") or {}
        print(f"\nTokens: {totals.get('input_tokens', 0)} in / "
              f"{totals.get('output_tokens', 0)} out   "
              f"Cost: ${totals.get('cost_usd', 0.0):.4f}")
        return 0
    if task.get("status") == "waiting_approval":
        _print_waiting_hint(task)
        return 0
    if task.get("status") == "rejected":
        print(f"{task['code']} rejected — the crew stands down.")
        return 0
    print(f"Error: {task['code']} {task.get('status')}: "
          f"{task.get('error') or 'unknown error'}", file=sys.stderr)
    if task.get("status") == "failed" and any(
            step["status"] == "failed" for step in task["steps"]):
        print(f"  Resume:   foundercrew resume {task['code']}", file=sys.stderr)
    return 1


def _make_engine(home: Path) -> Engine:
    provider = get_provider()
    if provider.is_demo:
        print("(demo mode — connect a model for real work: set "
              "ANTHROPIC_API_KEY or FOUNDERCREW_API_KEY)")
    return Engine(home, provider=provider, on_event=_progress_printer)


def cmd_run(args: argparse.Namespace, home: Path) -> int:
    engine = _make_engine(home)
    task = engine.run_goal(args.goal, crew_name=args.crew,
                           approve_all=args.approve_all, input_paths=args.input)
    return _report_task(task)


def cmd_approve(args: argparse.Namespace, home: Path) -> int:
    engine = _make_engine(home)
    task = engine.approve(args.code, step_id=args.step)
    return _report_task(task)


def cmd_export(args: argparse.Namespace, home: Path) -> int:
    task = Store(home).get(args.code)
    if task is None:
        raise ValueError(f"task '{args.code}' not found")
    output_dir = args.output_dir or home / "data" / "exports"
    try:
        target = export_run(task, output_dir, include_inputs=args.include_inputs)
    except OSError as exc:
        raise ValueError(f"could not write export: {exc}") from exc
    print(f"Run summary: {target / 'run.json'}")
    if task.get("deliverable") is not None:
        print(f"Deliverable: {target / 'deliverable.md'}")
    return 0


def cmd_resume(args: argparse.Namespace, home: Path) -> int:
    return _report_task(_make_engine(home).resume(args.code))


def cmd_reject(args: argparse.Namespace, home: Path) -> int:
    engine = _make_engine(home)
    task = engine.reject(args.code, step_id=args.step)
    return _report_task(task)


# --------------------------------------------------------------------------
# serve / mcp (lazy imports — other modules own these)
# --------------------------------------------------------------------------

def cmd_serve(args: argparse.Namespace, home: Path) -> int:
    try:
        from .server import serve
    except ImportError:
        print("Error: the dashboard server (foundercrew.server) is not "
              "available in this build.", file=sys.stderr)
        return 1
    print(f"FounderCrew dashboard: http://localhost:{args.port}  (home: {home})")
    serve(home, args.port)
    return 0


def cmd_mcp(args: argparse.Namespace, home: Path) -> int:
    try:
        from .mcp import main as mcp_main
    except ImportError:
        print("Error: the MCP server (foundercrew.mcp) is not available "
              "in this build.", file=sys.stderr)
        return 1
    mcp_main(home)
    return 0


# --------------------------------------------------------------------------
# Argument parsing
# --------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="foundercrew",
        description="FounderCrew — one founder, a crew that manages itself. "
                    "Named AI employees hand tasks to each other under a "
                    "manager employee.",
    )
    parser.add_argument("--version", action="version",
                        version=f"foundercrew {__version__}")
    parser.add_argument("--home", default=None, metavar="DIR",
                        help="FounderCrew home directory "
                             "(default: $FOUNDERCREW_HOME, ./ if it has crews/, "
                             "else ~/.foundercrew)")

    # Also accept --home after the subcommand, for convenience.
    common = argparse.ArgumentParser(add_help=False)
    # default=SUPPRESS so an absent subcommand-level --home does not
    # clobber the global one already parsed.
    common.add_argument("--home", default=argparse.SUPPRESS, metavar="DIR",
                        help=argparse.SUPPRESS)

    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", parents=[common],
                       help="scaffold a FounderCrew home from bundled templates")
    p.add_argument("--crew", default="marketing",
                   help="crew to scaffold (default: marketing)")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("crew", parents=[common], help="inspect crews")
    crew_sub = p.add_subparsers(dest="crew_command", required=True)
    crew_sub.add_parser("list", parents=[common],
                        help="list crews").set_defaults(func=cmd_crew_list)
    show = crew_sub.add_parser("show", parents=[common],
                               help="show one crew in detail")
    show.add_argument("name")
    show.set_defaults(func=cmd_crew_show)

    p = sub.add_parser("employees", parents=[common], help="list employees")
    p.set_defaults(func=cmd_employees)

    p = sub.add_parser("run", parents=[common],
                       help="give the crew a goal and let them work")
    p.add_argument("goal", help='the goal, e.g. "launch our waitlist page"')
    p.add_argument("--crew", default="marketing",
                   help="crew to run (default: marketing)")
    p.add_argument("--input", action="append", default=[], metavar="PATH",
                   help="attach a UTF-8 Markdown, text, or CSV file (repeatable)")
    p.add_argument("--approve-all", action="store_true",
                   help="skip approval gates for this run")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("tasks", parents=[common], help="list tasks, newest first")
    p.set_defaults(func=cmd_tasks)

    p = sub.add_parser("task", parents=[common], help="show one task in detail")
    p.add_argument("code", help="task code, e.g. FC-0001")
    p.set_defaults(func=cmd_task)

    p = sub.add_parser("export", parents=[common], help="export a saved run to JSON and Markdown")
    p.add_argument("code", help="task code, e.g. FC-0001")
    p.add_argument("--output-dir", type=Path, metavar="PATH",
                   help="parent directory for the export (default: <home>/data/exports)")
    p.add_argument("--include-inputs", action="store_true",
                   help="include saved attachment contents in the JSON export")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("resume", parents=[common], help="resume a saved task from its failed step")
    p.add_argument("code", help="task code, e.g. FC-0001")
    p.set_defaults(func=cmd_resume)

    for name, func, help_text in (
            ("approve", cmd_approve, "approve a gated step and resume"),
            ("reject", cmd_reject, "reject a gated step and stop the task")):
        p = sub.add_parser(name, parents=[common], help=help_text)
        p.add_argument("code", help="task code, e.g. FC-0001")
        p.add_argument("--step", default=None,
                       help="step id (default: the awaiting step)")
        p.set_defaults(func=func)

    p = sub.add_parser("serve", parents=[common],
                       help="run the dashboard web server")
    p.add_argument("--port", type=int, default=8765)
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("mcp", parents=[common],
                       help="run the MCP server (stdio)")
    p.set_defaults(func=cmd_mcp)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.func is not cmd_mcp and isinstance(sys.stdout, TextIOWrapper):
        # Keep the caller's encoding, escaping characters it cannot represent.
        sys.stdout.reconfigure(errors="backslashreplace")
    home = resolve_home(getattr(args, "home", None))
    try:
        return args.func(args, home)
    except (ValueError, ProviderError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
