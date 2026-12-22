"""MCP server for FounderCrew over stdio (newline-delimited JSON-RPC 2.0).

Standard library only. Nothing is written to stdout except protocol
messages; diagnostics go to stderr.
"""

from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path
from typing import Any

from .engine import Engine
from .loading import load_crews, load_employees
from .store import Store

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "foundercrew", "version": "0.1.0"}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "crew_list",
        "description": "List the available FounderCrew crews (name, description, manager, members, step count).",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "employee_list",
        "description": "List the AI employees on the crew (handle, name, role).",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "goal_run",
        "description": (
            "Give the crew a goal and run it to completion or until a step "
            "needs approval. Returns the task code, status, and deliverable "
            "(or a note that it is waiting for approval)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "goal": {"type": "string", "description": "What the crew should achieve."},
                "crew": {"type": "string", "description": "Crew name (default: marketing)."},
                "approve_all": {
                    "type": "boolean",
                    "description": "Skip approval gates and run every step (default: false).",
                },
            },
            "required": ["goal"],
            "additionalProperties": False,
        },
    },
    {
        "name": "task_status",
        "description": "Get the full status of a task by its code (e.g. FC-0001), including steps and deliverable.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "Task code, e.g. FC-0001."}
            },
            "required": ["code"],
            "additionalProperties": False,
        },
    },
    {
        "name": "task_approve",
        "description": "Approve a task step that is waiting for approval and resume the run.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "Task code, e.g. FC-0001."},
                "step_id": {
                    "type": "string",
                    "description": "Optional step id to approve; defaults to the waiting step.",
                },
            },
            "required": ["code"],
            "additionalProperties": False,
        },
    },
]


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _values(loaded: Any) -> list[Any]:
    if isinstance(loaded, dict):
        return list(loaded.values())
    if isinstance(loaded, (list, tuple)):
        return list(loaded)
    return []


def _text_result(text: str, is_error: bool = False) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _task_summary_text(task: Any) -> str:
    if not isinstance(task, dict):
        return json.dumps(task, default=str, indent=2)
    code = task.get("code", "?")
    status = task.get("status", "?")
    lines = [f"Task {code}: {status}"]
    if task.get("goal"):
        lines.append(f"Goal: {task['goal']}")
    if status in ("waiting_approval", "awaiting_approval"):
        waiting = [
            s for s in task.get("steps", []) or []
            if isinstance(s, dict)
            and s.get("status") in ("waiting_approval", "awaiting_approval")
        ]
        for step in waiting:
            lines.append(
                "Waiting for approval: step "
                f"{step.get('id', '?')} — {step.get('title', '')} "
                f"(@{step.get('owner', '?')}). "
                f"Approve with task_approve {{\"code\": \"{code}\", "
                f"\"step_id\": \"{step.get('id', '')}\"}}."
            )
        if not waiting:
            lines.append(
                f"Waiting for approval. Approve with task_approve "
                f"{{\"code\": \"{code}\"}}."
            )
    if task.get("deliverable"):
        lines += ["", "Deliverable:", str(task["deliverable"])]
    totals = task.get("totals")
    if isinstance(totals, dict) and totals:
        lines.append(
            "\nTotals: "
            f"{totals.get('input_tokens', 0)} in / "
            f"{totals.get('output_tokens', 0)} out tokens, "
            f"${float(totals.get('cost_usd') or 0):.4f}"
        )
    return "\n".join(lines)


class _Tools:
    def __init__(self, home: Any) -> None:
        self.home = Path(home)

    def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        try:
            handler = getattr(self, f"tool_{name}", None)
            if handler is None:
                return _text_result(f"Unknown tool: {name}", is_error=True)
            return handler(args or {})
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            return _text_result(f"{type(exc).__name__}: {exc}", is_error=True)

    def tool_crew_list(self, args: dict[str, Any]) -> dict[str, Any]:
        crews = []
        for crew in _values(load_crews(self.home)):
            steps = _get(crew, "steps", []) or []
            try:
                count = len(steps)
            except TypeError:
                count = int(steps) if isinstance(steps, (int, float)) else 0
            crews.append(
                {
                    "name": _get(crew, "name", ""),
                    "description": _get(crew, "description", ""),
                    "manager": _get(crew, "manager", ""),
                    "members": _get(crew, "members", []),
                    "steps": count,
                }
            )
        return _text_result(json.dumps(crews, default=str, indent=2))

    def tool_employee_list(self, args: dict[str, Any]) -> dict[str, Any]:
        employees = [
            {
                "handle": _get(e, "handle", ""),
                "name": _get(e, "name", ""),
                "role": _get(e, "role", ""),
            }
            for e in _values(load_employees(self.home))
        ]
        return _text_result(json.dumps(employees, default=str, indent=2))

    def tool_goal_run(self, args: dict[str, Any]) -> dict[str, Any]:
        goal = args.get("goal")
        if not isinstance(goal, str) or not goal.strip():
            return _text_result("goal must be a non-empty string", is_error=True)
        crew = args.get("crew") or "marketing"
        task = Engine(self.home).run_goal(
            goal.strip(),
            crew_name=crew,
            approve_all=bool(args.get("approve_all", False)),
        )
        return _text_result(
            _task_summary_text(task),
            is_error=isinstance(task, dict) and task.get("status") == "failed",
        )

    def tool_task_status(self, args: dict[str, Any]) -> dict[str, Any]:
        code = args.get("code")
        if not isinstance(code, str) or not code.strip():
            return _text_result("code must be a non-empty string", is_error=True)
        try:
            task = Store(self.home).get(code.strip())
        except (KeyError, FileNotFoundError):
            task = None
        if not task:
            return _text_result(f"Task not found: {code}", is_error=True)
        return _text_result(
            _task_summary_text(task)
            + "\n\nFull task:\n"
            + json.dumps(task, default=str, indent=2)
        )

    def tool_task_approve(self, args: dict[str, Any]) -> dict[str, Any]:
        code = args.get("code")
        if not isinstance(code, str) or not code.strip():
            return _text_result("code must be a non-empty string", is_error=True)
        result = Engine(self.home).approve(code.strip(), args.get("step_id"))
        task = result if isinstance(result, dict) else None
        if task is None:
            try:
                task = Store(self.home).get(code.strip())
            except (KeyError, FileNotFoundError):
                task = None
        if not task:
            return _text_result(f"Approved {code}.")
        return _text_result(_task_summary_text(task))


def _handle(message: dict[str, Any], tools: _Tools) -> dict[str, Any] | None:
    method = message.get("method")
    msg_id = message.get("id")
    is_notification = "id" not in message

    def result(payload: Any) -> dict[str, Any] | None:
        if is_notification:
            return None
        return {"jsonrpc": "2.0", "id": msg_id, "result": payload}

    def error(code: int, text: str) -> dict[str, Any] | None:
        if is_notification:
            return None
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": code, "message": text},
        }

    if method == "initialize":
        return result(
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            }
        )
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if method == "ping":
        return result({})
    if method == "tools/list":
        return result({"tools": TOOLS})
    if method == "tools/call":
        params = message.get("params") or {}
        name = params.get("name", "")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            return result(_text_result("arguments must be an object", is_error=True))
        return result(tools.call(name, arguments))
    if is_notification:
        return None  # unknown notifications are ignored per JSON-RPC
    return error(-32601, f"Method not found: {method}")


def main(home: Any) -> None:
    """Run the MCP server on stdin/stdout until EOF."""
    tools = _Tools(home)
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError as exc:
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            out.write(json.dumps(response) + "\n")
            out.flush()
            continue
        if not isinstance(message, dict):
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "Invalid Request"},
            }
            out.write(json.dumps(response) + "\n")
            out.flush()
            continue
        try:
            response = _handle(message, tools)
        except Exception as exc:  # keep the protocol loop alive
            traceback.print_exc(file=sys.stderr)
            if "id" not in message:
                continue
            response = {
                "jsonrpc": "2.0",
                "id": message.get("id"),
                "error": {"code": -32603, "message": f"Internal error: {exc}"},
            }
        if response is not None:
            out.write(json.dumps(response, default=str) + "\n")
            out.flush()
