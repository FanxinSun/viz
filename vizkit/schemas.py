"""JSON Schema (draft 2020-12) validation of every file vizkit reads.

An error names the file, the item (by its ``id``, or the position in the list) and the failing field.
"""

from __future__ import annotations

import functools
import json
from pathlib import Path
from typing import Any

import jsonschema

from .errors import ValidationError

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schema"
SCHEMA_NAMES = ("watch", "products", "project", "iterations", "eye", "snapshot", "series", "figures", "card", "probes", "probe_runs", "steps", "questions", "blockers", "projects")
MAX_REPORTED = 12


@functools.lru_cache(maxsize=None)
def load_schema(name: str) -> dict:
    path = SCHEMA_DIR / f"{name}.schema.json"
    schema = json.loads(path.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    return schema


def _describe(data: Any, path: list) -> tuple:
    """(item description or None, dotted field path) for an error at ``path`` inside ``data``."""
    item = None
    rest = list(path)
    if isinstance(data, list) and rest and isinstance(rest[0], int):
        idx = rest.pop(0)
        entry = data[idx] if idx < len(data) else None
        ident = entry.get("id") if isinstance(entry, dict) else None
        item = f"item '{ident}'" if ident is not None else f"item #{idx}"
    elif isinstance(data, dict) and len(rest) >= 2 and rest[0] == "parameters":
        item = f"parameter '{rest[1]}'"
        rest = rest[2:]
    return item, ".".join(str(p) for p in rest)


def validate(name: str, data: Any, file: Any) -> None:
    """Validate ``data`` against schema ``name``; raise ValidationError naming file, item and field."""
    validator = jsonschema.Draft202012Validator(load_schema(name))
    errors = sorted(validator.iter_errors(data), key=lambda e: [str(p) for p in e.absolute_path])
    if not errors:
        return
    lines = []
    for err in errors[:MAX_REPORTED]:
        item, field = _describe(data, list(err.absolute_path))
        parts = [str(file)]
        if item:
            parts.append(item)
        if field:
            parts.append(f"field '{field}'")
        message = err.message if len(err.message) <= 240 else err.message[:237] + "..."
        lines.append(": ".join(parts) + ": " + message)
    if len(errors) > MAX_REPORTED:
        lines.append(f"{file}: ... and {len(errors) - MAX_REPORTED} more error(s)")
    raise ValidationError("\n".join(lines))
