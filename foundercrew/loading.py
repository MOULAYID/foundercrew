"""Loading employees and crews from a FounderCrew home directory.

Home layout::

    <home>/
        employees/<handle>/{IDENTITY.md, SOUL.md, MEMORY.md, skills/*.md}
        crews/<name>.json
        data/tasks.json

Home resolution order: explicit ``--home`` flag, then the
``FOUNDERCREW_HOME`` environment variable, then the current working
directory if it contains a ``crews/`` directory, then ``~/.foundercrew``.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .structured import required_fields_error


@dataclass
class Employee:
    """One named AI employee, defined entirely by markdown files."""

    handle: str
    name: str
    role: str
    identity: str = ""
    soul: str = ""
    memory: str = ""
    skills: dict[str, str] = field(default_factory=dict)


@dataclass
class Crew:
    """A crew: a manager employee plus members and a step template."""

    name: str
    description: str = ""
    manager: str = ""
    members: list[str] = field(default_factory=list)
    steps: list[dict] = field(default_factory=list)


def resolve_home(explicit: str | Path | None = None) -> Path:
    """Resolve the FounderCrew home directory.

    Order: *explicit* (the ``--home`` flag) > ``FOUNDERCREW_HOME`` env var
    > current directory when it has a ``crews/`` folder > ``~/.foundercrew``.
    """
    if explicit:
        return Path(explicit).expanduser()
    env = os.environ.get("FOUNDERCREW_HOME")
    if env:
        return Path(env).expanduser()
    cwd = Path.cwd()
    if (cwd / "crews").is_dir():
        return cwd
    return Path.home() / ".foundercrew"


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


# "# Name — Role" (em dash, en dash, or hyphen surrounded by spaces).
_HEADING_RE = re.compile(r"^#\s+(.+?)\s*$")
_ROLE_LINE_RE = re.compile(r"^\s*(?:\*\*)?role(?:\*\*)?\s*:\s*(.+?)\s*$", re.IGNORECASE)
_DASH_SPLIT_RE = re.compile(r"\s+[—–-]\s+")


def _parse_identity(handle: str, identity: str) -> tuple[str, str]:
    """Extract (name, role) from IDENTITY.md content.

    Accepts ``# Name — Role`` as the first heading, or ``# Name`` plus a
    ``Role: x`` line anywhere near the top. Falls back to the handle.
    """
    name = ""
    role = ""
    for line in identity.splitlines():
        if not name:
            match = _HEADING_RE.match(line)
            if match:
                heading = match.group(1).strip().strip("*").strip()
                parts = _DASH_SPLIT_RE.split(heading, maxsplit=1)
                name = parts[0].strip()
                if len(parts) == 2:
                    role = parts[1].strip()
                continue
        if not role:
            match = _ROLE_LINE_RE.match(line)
            if match:
                role = match.group(1).strip().strip("*").strip()
        if name and role:
            break
    return name or handle, role


def load_employees(home: str | Path) -> dict[str, Employee]:
    """Load every employee under ``<home>/employees/<handle>/``.

    Directories without an IDENTITY.md are skipped. Returns a dict keyed
    by handle, in alphabetical handle order.
    """
    employees: dict[str, Employee] = {}
    root = Path(home) / "employees"
    if not root.is_dir():
        return employees
    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        identity_path = entry / "IDENTITY.md"
        if not identity_path.is_file():
            continue
        handle = entry.name
        identity = _read_text(identity_path)
        name, role = _parse_identity(handle, identity)
        skills: dict[str, str] = {}
        skills_dir = entry / "skills"
        if skills_dir.is_dir():
            for skill_file in sorted(skills_dir.glob("*.md")):
                skills[skill_file.stem] = _read_text(skill_file)
        employees[handle] = Employee(
            handle=handle,
            name=name,
            role=role,
            identity=identity,
            soul=_read_text(entry / "SOUL.md"),
            memory=_read_text(entry / "MEMORY.md"),
            skills=skills,
        )
    return employees


def load_crews(home: str | Path) -> dict[str, Crew]:
    """Load every crew under ``<home>/crews/<name>.json``.

    Files that are not valid JSON objects are skipped here; use
    :func:`validate_home` to surface those problems to the user.
    """
    crews: dict[str, Crew] = {}
    root = Path(home) / "crews"
    if not root.is_dir():
        return crews
    for path in sorted(root.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        name = str(data.get("name") or path.stem)
        members = data.get("members") or []
        steps = data.get("steps") or []
        crews[name] = Crew(
            name=name,
            description=str(data.get("description") or ""),
            manager=str(data.get("manager") or ""),
            members=[str(m) for m in members if isinstance(m, str)],
            steps=[s for s in steps if isinstance(s, dict)],
        )
    return crews


def validate_home(home: str | Path) -> list[str]:
    """Return a list of human-readable problems with *home* (empty = OK)."""
    home = Path(home)
    errors: list[str] = []

    if not home.is_dir():
        return [f"home directory does not exist: {home} (run `foundercrew init`)"]

    employees_dir = home / "employees"
    crews_dir = home / "crews"
    if not employees_dir.is_dir():
        errors.append(f"missing employees/ directory in {home}")
    if not crews_dir.is_dir():
        errors.append(f"missing crews/ directory in {home}")

    employees = load_employees(home)
    if employees_dir.is_dir() and not employees:
        errors.append("no employees found (expected employees/<handle>/IDENTITY.md)")

    # Surface crew files that load_crews had to skip.
    if crews_dir.is_dir():
        crew_files = sorted(crews_dir.glob("*.json"))
        if not crew_files:
            errors.append("no crews found (expected crews/<name>.json)")
        for path in crew_files:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError) as exc:
                errors.append(f"crews/{path.name}: cannot read ({exc})")
                continue
            except json.JSONDecodeError as exc:
                errors.append(f"crews/{path.name}: invalid JSON ({exc})")
                continue
            if not isinstance(data, dict):
                errors.append(f"crews/{path.name}: top level must be a JSON object")

    for crew in load_crews(home).values():
        prefix = f"crew '{crew.name}'"
        if not crew.manager:
            errors.append(f"{prefix}: no manager set")
        elif crew.manager not in employees:
            errors.append(f"{prefix}: manager '@{crew.manager}' is not a known employee")
        if not crew.members:
            errors.append(f"{prefix}: no members listed")
        for member in crew.members:
            if member not in employees:
                errors.append(f"{prefix}: member '@{member}' is not a known employee")
        if crew.manager and crew.members and crew.manager not in crew.members:
            errors.append(f"{prefix}: manager '@{crew.manager}' is not in members")
        if not crew.steps:
            errors.append(f"{prefix}: no steps defined")

        step_ids: list[str] = []
        for index, step in enumerate(crew.steps):
            label = f"{prefix} step {index + 1}"
            step_id = step.get("id")
            if not isinstance(step_id, str) or not step_id:
                errors.append(f"{label}: missing 'id'")
                continue
            label = f"{prefix} step '{step_id}'"
            if step_id in step_ids:
                errors.append(f"{label}: duplicate step id")
            step_ids.append(step_id)
            if not step.get("title"):
                errors.append(f"{label}: missing 'title'")
            owner = step.get("owner")
            if not owner:
                errors.append(f"{label}: missing 'owner'")
            elif owner not in employees:
                errors.append(f"{label}: owner '@{owner}' is not a known employee")
            elif crew.members and owner not in crew.members:
                errors.append(f"{label}: owner '@{owner}' is not a crew member")
            if not step.get("instruction"):
                errors.append(f"{label}: missing 'instruction'")
            depends_on = step.get("depends_on", [])
            if not isinstance(depends_on, list):
                errors.append(f"{label}: 'depends_on' must be a list")
            if "required_fields" in step:
                problem = required_fields_error(step["required_fields"])
                if problem:
                    errors.append(f"{label}: {problem}")

        known = set(step_ids)
        for step in crew.steps:
            depends_on = step.get("depends_on") or []
            if isinstance(depends_on, list):
                for dep in depends_on:
                    if dep not in known:
                        errors.append(
                            f"{prefix} step '{step.get('id')}': "
                            f"depends on unknown step '{dep}'"
                        )
                    if dep == step.get("id"):
                        errors.append(
                            f"{prefix} step '{step.get('id')}': depends on itself"
                        )

        cycle = _find_cycle(crew.steps)
        if cycle:
            errors.append(f"{prefix}: dependency cycle: {' -> '.join(cycle)}")

    return errors


def _find_cycle(steps: list[dict]) -> list[str]:
    """Return one dependency cycle as a list of step ids, or []."""
    deps: dict[str, list[str]] = {}
    for step in steps:
        step_id = step.get("id")
        if isinstance(step_id, str):
            raw = step.get("depends_on") or []
            deps[step_id] = [d for d in raw if isinstance(d, str) and d in
                             {s.get("id") for s in steps}] if isinstance(raw, list) else []

    visiting: list[str] = []
    done: set[str] = set()

    def visit(node: str) -> list[str]:
        if node in done:
            return []
        if node in visiting:
            return visiting[visiting.index(node):] + [node]
        visiting.append(node)
        for dep in deps.get(node, []):
            found = visit(dep)
            if found:
                return found
        visiting.pop()
        done.add(node)
        return []

    for node in deps:
        found = visit(node)
        if found:
            return found
    return []
