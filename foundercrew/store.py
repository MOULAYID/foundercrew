"""Task persistence: ``<home>/data/tasks.json``.

File shape: ``{"counter": int, "tasks": [task, ...]}`` with tasks stored
oldest-first (``list()`` returns newest first). Writes are atomic:
write to a temp file in the same directory, then ``os.replace``.
"""

from __future__ import annotations

import copy
import json
import os
import re
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

_CODE_RE = re.compile(r"^FC-(\d+)$", re.IGNORECASE)


class Store:
    """JSON-backed task store rooted at a FounderCrew home directory."""

    def __init__(self, home: str | Path):
        self.home = Path(home)
        self.path = self.home / "data" / "tasks.json"
        self._lock = threading.Lock()

    @contextmanager
    def _write_lock(self):
        """Serialize read-modify-write operations across processes."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, self.path.with_suffix(".lock").open("a+b") as lock:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            yield  # Closing the file releases the lock, including on failure.

    # -- raw load/save -----------------------------------------------------

    def load(self) -> dict:
        """Return the raw ``{"counter", "tasks"}`` dict (empty if no file)."""
        if not self.path.is_file():
            return {"counter": 0, "tasks": []}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            # A corrupt store should not crash the crew; treat as empty.
            # (The corrupt file is only overwritten on the next save.)
            return {"counter": 0, "tasks": []}
        if not isinstance(data, dict):
            return {"counter": 0, "tasks": []}
        tasks = data.get("tasks")
        counter = data.get("counter")
        return {
            "counter": counter if isinstance(counter, int) else 0,
            "tasks": tasks if isinstance(tasks, list) else [],
        }

    def save(self, data: dict) -> None:
        """Atomically persist the raw store dict."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.path.parent), prefix=".tasks-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, self.path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    # -- task operations ---------------------------------------------------

    def next_code(self) -> str:
        """Reserve and return the next task code, e.g. ``FC-0001``.

        The counter is persisted immediately so codes are never reused,
        even if the process exits before the task itself is added.
        """
        with self._write_lock():
            data = self.load()
            highest = data["counter"]
            for task in data["tasks"]:
                match = _CODE_RE.match(str(task.get("code", ""))) \
                    if isinstance(task, dict) else None
                if match:
                    highest = max(highest, int(match.group(1)))
            data["counter"] = highest + 1
            self.save(data)
            return f"FC-{data['counter']:04d}"

    def add(self, task: dict) -> dict:
        """Append *task* (replacing any existing task with the same code)."""
        with self._write_lock():
            data = self.load()
            code = str(task.get("code", ""))
            data["tasks"] = [t for t in data["tasks"]
                             if not (isinstance(t, dict) and t.get("code") == code)]
            data["tasks"].append(copy.deepcopy(task))
            match = _CODE_RE.match(code)
            if match:
                data["counter"] = max(data["counter"], int(match.group(1)))
            self.save(data)
        return task

    def get(self, code: str) -> dict | None:
        """Return a copy of the task with *code* (case-insensitive), or None."""
        wanted = str(code).strip().upper()
        for task in self.load()["tasks"]:
            if isinstance(task, dict) and str(task.get("code", "")).upper() == wanted:
                return copy.deepcopy(task)
        return None

    def update(self, task: dict, *, expected: dict | None = None) -> dict:
        """Replace the stored task with the same code, keeping its position
        in creation order (adds it at the end if absent).

        If supplied, *expected* must match the stored task before replacement.
        """
        with self._write_lock():
            data = self.load()
            code = str(task.get("code", ""))
            for index, existing in enumerate(data["tasks"]):
                if isinstance(existing, dict) and existing.get("code") == code:
                    if expected is not None and existing != expected:
                        raise ValueError(f"{code} changed; check its current status")
                    data["tasks"][index] = copy.deepcopy(task)
                    break
            else:
                if expected is not None:
                    raise ValueError(f"task '{code}' not found")
                data["tasks"].append(copy.deepcopy(task))
                match = _CODE_RE.match(code)
                if match:
                    data["counter"] = max(data["counter"], int(match.group(1)))
            self.save(data)
        return task

    def list(self) -> list[dict]:
        """All tasks, newest first."""
        tasks = [t for t in self.load()["tasks"] if isinstance(t, dict)]
        return copy.deepcopy(list(reversed(tasks)))
