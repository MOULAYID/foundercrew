"""Local HTTP server for FounderCrew.

Local-first by design: binds to 127.0.0.1 only and has no auth. Anyone who
can reach this port is already on your machine; do not expose it to a
network without putting your own authenticated proxy in front of it.

Standard library only.
"""

from __future__ import annotations

import json
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from .engine import Engine
from .loading import load_crews, load_employees
from .store import Store


# --------------------------------------------------------------------------
# Small helpers (tolerant of dataclasses, plain objects, and dicts)
# --------------------------------------------------------------------------

def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _crew_summary(crew: Any) -> dict[str, Any]:
    steps = _get(crew, "steps", []) or []
    try:
        count = len(steps)
    except TypeError:
        count = int(steps) if isinstance(steps, (int, float)) else 0
    members = _get(crew, "members", []) or []
    return {
        "name": _get(crew, "name", ""),
        "description": _get(crew, "description", ""),
        "manager": _get(crew, "manager", ""),
        "members": list(members) if isinstance(members, (list, tuple)) else members,
        # Both spellings: "steps" is the count per the API contract;
        # "steps_count" is unambiguous for other clients.
        "steps": count,
        "steps_count": count,
    }


def _employee_summary(employee: Any) -> dict[str, Any]:
    return {
        "handle": _get(employee, "handle", ""),
        "name": _get(employee, "name", ""),
        "role": _get(employee, "role", ""),
    }


def _task_details(task: dict) -> dict:
    if "inputs" not in task:
        return task
    return {**task, "inputs": [{"name": item["name"]} for item in task["inputs"]]}


def _values(loaded: Any) -> list[Any]:
    """load_* return dicts keyed by handle/name; accept lists too."""
    if isinstance(loaded, dict):
        return list(loaded.values())
    if isinstance(loaded, (list, tuple)):
        return list(loaded)
    return []


def _run_in_background(fn, *args, **kwargs) -> None:
    def target() -> None:
        try:
            fn(*args, **kwargs)
        except Exception:  # engine persists task state; never kill server
            traceback.print_exc()

    threading.Thread(target=target, daemon=True).start()


# --------------------------------------------------------------------------
# Server
# --------------------------------------------------------------------------

def make_handler(home: Any):
    home_path = Path(home)
    dashboard_path = Path(__file__).resolve().parent / "dashboard.html"

    class Handler(BaseHTTPRequestHandler):
        server_version = "FounderCrew/0.1.0"
        protocol_version = "HTTP/1.1"

        # -- plumbing ------------------------------------------------------
        def log_message(self, fmt, *args):  # keep console quiet-ish
            import sys

            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            try:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                # Permissive CORS for localhost development only.
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header(
                    "Access-Control-Allow-Methods", "GET, POST, OPTIONS"
                )
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _json(self, status: int, payload: Any) -> None:
            body = json.dumps(payload, default=str).encode("utf-8")
            self._send(status, body, "application/json; charset=utf-8")

        def _error(self, status: int, message: str) -> None:
            self._json(status, {"error": message})

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            if not raw.strip():
                return {}
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("JSON body must be an object")
            return data

        # -- routing -------------------------------------------------------
        def do_OPTIONS(self):  # noqa: N802 (http.server naming)
            self._send(204, b"", "text/plain")

        def do_GET(self):  # noqa: N802
            self._dispatch("GET")

        def do_POST(self):  # noqa: N802
            self._dispatch("POST")

        def do_HEAD(self):  # noqa: N802
            self._dispatch("GET")

        def _dispatch(self, method: str) -> None:
            try:
                path = urlparse(self.path).path
                if len(path) > 1:
                    path = path.rstrip("/") or "/"
                parts = [unquote(p) for p in path.split("/") if p]

                if method == "GET" and path == "/":
                    return self._dashboard()
                if method == "GET" and parts == ["v1", "crews"]:
                    crews = [_crew_summary(c) for c in _values(load_crews(home_path))]
                    return self._json(200, crews)
                if method == "GET" and parts == ["v1", "employees"]:
                    employees = [
                        _employee_summary(e)
                        for e in _values(load_employees(home_path))
                    ]
                    return self._json(200, employees)
                if method == "GET" and parts == ["v1", "tasks"]:
                    return self._json(200, [_task_details(task)
                                            for task in Store(home_path).list()])
                if method == "GET" and len(parts) == 3 and parts[:2] == ["v1", "tasks"]:
                    return self._get_task(parts[2])
                if method == "POST" and parts == ["v1", "goals"]:
                    return self._create_goal()
                if (
                    method == "POST"
                    and len(parts) == 4
                    and parts[:2] == ["v1", "tasks"]
                    and parts[3] == "resume"
                ):
                    return self._resume_task(parts[2])
                if (
                    method == "POST"
                    and len(parts) == 4
                    and parts[:2] == ["v1", "tasks"]
                    and parts[3] in ("approve", "reject")
                ):
                    return self._decide(parts[2], parts[3])

                return self._error(404, f"not found: {method} {path}")
            except json.JSONDecodeError:
                self._error(400, "invalid JSON body")
            except ValueError as exc:
                self._error(400, str(exc))
            except Exception as exc:  # never crash the handler
                traceback.print_exc()
                try:
                    self._error(500, f"{type(exc).__name__}: {exc}")
                except Exception:
                    pass

        # -- route handlers ------------------------------------------------
        def _dashboard(self) -> None:
            try:
                body = dashboard_path.read_bytes()
            except OSError:
                return self._error(500, "dashboard.html not found")
            self._send(200, body, "text/html; charset=utf-8")

        def _get_task(self, code: str) -> None:
            try:
                task = Store(home_path).get(code)
            except (KeyError, FileNotFoundError):
                task = None
            if not task:
                return self._error(404, f"task not found: {code}")
            self._json(200, _task_details(task))

        def _create_goal(self) -> None:
            data = self._read_json()
            goal = data.get("goal")
            if not isinstance(goal, str) or not goal.strip():
                return self._error(400, "goal must be a non-empty string")
            crew = data.get("crew") or "marketing"
            if not isinstance(crew, str):
                return self._error(400, "crew must be a string")
            approve_all = bool(data.get("approve_all", False))
            _run_in_background(
                lambda: Engine(home_path).run_goal(
                    goal.strip(), crew_name=crew, approve_all=approve_all
                )
            )
            self._json(202, {"status": "started", "goal": goal.strip(), "crew": crew})

        def _resume_task(self, code: str) -> None:
            self._read_json()
            task = Store(home_path).get(code)
            if task is None:
                return self._error(404, f"task not found: {code}")
            try:
                resume = Engine(home_path).prepare_resume(task["code"])
            except ValueError as exc:
                return self._error(409, str(exc))
            _run_in_background(resume)
            self._json(202, {"status": "started", "code": task["code"], "action": "resume"})

        def _decide(self, code: str, action: str) -> None:
            data = self._read_json()
            step_id = data.get("step_id")
            try:
                task = Store(home_path).get(code)
            except (KeyError, FileNotFoundError):
                task = None
            if not task:
                return self._error(404, f"task not found: {code}")

            def resume() -> None:
                engine = Engine(home_path)
                if action == "approve":
                    engine.approve(code, step_id)
                else:
                    engine.reject(code, step_id)

            _run_in_background(resume)
            self._json(202, {"status": "started", "code": code, "action": action})

    return Handler


def serve(home: Any, port: int = 8765) -> None:
    """Serve the dashboard + API on http://127.0.0.1:<port>/ (blocking)."""
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(home))
    server.daemon_threads = True
    print(f"FounderCrew dashboard: http://127.0.0.1:{port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nFounderCrew stopped.", flush=True)
    finally:
        server.server_close()
