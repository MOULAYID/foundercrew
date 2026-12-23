"""Export saved runs as a portable JSON summary and Markdown deliverable."""

import json
import re
from contextlib import suppress
from pathlib import Path


_RUN_FIELDS = ("code", "goal", "crew", "status", "created_at", "updated_at",
               "error", "planning", "totals")
_STEP_FIELDS = ("id", "title", "owner", "depends_on", "status", "requires_approval", "required_fields",
                "approved", "started_at", "finished_at", "provider", "model",
                "input_tokens", "output_tokens", "cost_usd", "attempts")


def export_run(task: dict, output_dir: Path, *, include_inputs: bool = False) -> Path:
    """Write a saved run to a new directory named after its task code."""
    code = task["code"]
    if not re.fullmatch(r"FC-[0-9]+", code):
        raise ValueError(f"invalid task code: {code!r}")

    deliverable = task.get("deliverable")
    summary = {field: task[field] for field in _RUN_FIELDS if field in task}
    summary["schema_version"] = 1
    summary["steps"] = [
        {field: step[field] for field in _STEP_FIELDS if field in step}
        for step in task.get("steps", [])
    ]
    summary["inputs"] = [
        {"name": item["name"], "text": item["text"]} if include_inputs
        else {"name": item["name"]}
        for item in task.get("inputs", [])
    ]
    summary["deliverable"] = "deliverable.md" if deliverable is not None else None
    files = {"run.json": json.dumps(summary, indent=2, ensure_ascii=False) + "\n"}
    if deliverable is not None:
        files["deliverable.md"] = deliverable

    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / code
    try:
        target.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"export path already exists: {target}") from exc
    try:
        for name, contents in files.items():
            (target / name).write_text(contents, encoding="utf-8", newline="")
    except OSError:
        for name in files:
            with suppress(OSError):
                (target / name).unlink(missing_ok=True)
        with suppress(OSError):
            target.rmdir()
        raise
    return target
