"""The ledgers of states: steps, questions and blockers (step 3; plan D8, D18).

Each is a list of records in a YAML file under ``viz/ledger/``. They record *states*, never an *ordering* (a project's plan has one execution order, and a ledger that carried another could compete with it). So:

* the **validator** rejects, anywhere in the file and whatever the nesting, a key that says "in this order": ``order, sequence, seq,
  next, previous_step, after, before, then, priority, rank, position, step_number`` (checked before the schema, so the message
  names the rule and not a stray property);
* the **writer** always stores the records sorted by ``id``, so that the position of a record in the file means nothing.
"""

from __future__ import annotations

from typing import Any, Dict, List, Sequence

from . import io, schemas
from .errors import ValidationError

FORBIDDEN_KEYS = ("order", "sequence", "seq", "next", "previous_step", "after", "before", "then", "priority", "rank", "position", "step_number")


def ordering_keys(obj: Any, path: tuple = ()) -> List[tuple]:
    """``[(path, key)]`` of every forbidden key in nested dicts and lists, in file order."""
    found: List[tuple] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in FORBIDDEN_KEYS:
                found.append((path, str(k)))
            found += ordering_keys(v, path + (str(k),))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            ident = v.get("id") if isinstance(v, dict) else None
            found += ordering_keys(v, path + (f"item '{ident}'" if ident is not None else f"item #{i}",))
    return found


def check_no_ordering(data: Any, where: Any) -> None:
    found = ordering_keys(data)
    if found:
        path, key = found[0]
        place = ": ".join([str(where)] + list(path)) if path else str(where)
        more = f" (and {len(found) - 1} more)" if len(found) > 1 else ""
        raise ValidationError(f"{place}: the key '{key}' is an ordering{more}: a ledger records states and carries no ordering "
                              f"(a ledger records states, never an order; the keys {', '.join(FORBIDDEN_KEYS)} are never accepted)")


def by_id(records: Sequence[dict]) -> List[dict]:
    return sorted(records, key=lambda r: r["id"])


def read_ledger(path, schema_name: str, label: str) -> List[dict]:
    """The records of a ledger file (an absent or empty file has none): no ordering key, valid against its schema, ids unique."""
    if not path.is_file():
        return []
    data = io.read_yaml(path)
    data = [] if data is None else data
    check_no_ordering(data, path)
    schemas.validate(schema_name, data, path)
    seen = set()
    for rec in data:
        if rec["id"] in seen:
            raise ValidationError(f"{path}: item '{rec['id']}': field 'id': duplicate {label} id")
        seen.add(rec["id"])
    return data


def write_ledger(path, records: Sequence[dict], field_order: Sequence[str], keep: Sequence[str] = ()) -> None:
    """Write the records sorted by id, each with its fields in ``field_order``; a field that is None or empty is left out unless it is
    in ``keep``."""
    out: List[Dict[str, Any]] = []
    for rec in by_id(records):
        row: Dict[str, Any] = {}
        for k in field_order:
            v = rec.get(k)
            if isinstance(v, dict):  # a nested mapping (blocks, evidence, compute_s) keeps only what it says
                v = {a: b for a, b in v.items() if not (b is None or b == [] or b == {})}
            if k in keep or not (v is None or v == [] or v == {}):
                row[k] = v
        out.append(row)
    check_no_ordering(out, path)
    io.write_yaml(path, out)
