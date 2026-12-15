"""Persistent, user-approved employee matches (roster name -> RosterData employee).

When the user confirms a match manually it is remembered here, so next month's roster is matched
automatically. Rules:

* a saved match is applied only when its RosterData employee is present - and unique - in the uploaded
  RosterData workbook (looked up by employee number, falling back to the exact name);
* a roster name that appears twice in the same roster is never resolved from a saved match;
* nothing is ever matched by similarity alone.

Stored as JSON in the data folder (local disk only). Only names and employee numbers are kept.
"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from typing import Any

from ..config import AppError, settings
from ..utils.normalize import clean_text, norm_name

_lock = threading.Lock()
MAX_MAPPINGS = 5000


def _path():
    return settings.data_dir / "employee_mappings.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read() -> list[dict[str, Any]]:
    p = _path()
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data.get("mappings", []) if isinstance(data, dict) else []
    except (OSError, ValueError):
        return []


def _write(items: list[dict[str, Any]]) -> None:
    settings.ensure_dirs()
    tmp = _path().with_suffix(".tmp")
    tmp.write_text(json.dumps({"mappings": items[:MAX_MAPPINGS]}, indent=1), encoding="utf-8")
    tmp.replace(_path())


def norm_no(value: object) -> str:
    return clean_text(value).upper()


def list_mappings() -> list[dict[str, Any]]:
    with _lock:
        return sorted(_read(), key=lambda m: m.get("roster_name", "").lower())


def by_roster_name() -> dict[str, dict[str, Any]]:
    return {m["roster_norm"]: m for m in list_mappings()}


def remember(roster_name: str, employee_no: str | None, employee_name: str) -> dict[str, Any]:
    """Insert or update the approved match for ``roster_name``."""
    rn = norm_name(roster_name)
    if not rn or not clean_text(employee_name):
        raise AppError("A saved match needs a roster name and a RosterData employee name.", 422,
                       code="invalid_mapping")
    with _lock:
        items = _read()
        for m in items:
            if m["roster_norm"] == rn:
                m.update(employee_no=norm_no(employee_no) or None, employee_name=clean_text(employee_name),
                         updated=_now())
                _write(items)
                return m
        rec = {"id": uuid.uuid4().hex, "roster_name": clean_text(roster_name), "roster_norm": rn,
               "employee_no": norm_no(employee_no) or None, "employee_name": clean_text(employee_name),
               "created": _now(), "updated": _now(), "uses": 0}
        items.append(rec)
        _write(items)
        return rec


def update(mapping_id: str, roster_name: str | None, employee_no: str | None,
           employee_name: str | None) -> dict[str, Any]:
    with _lock:
        items = _read()
        for m in items:
            if m["id"] == mapping_id:
                if roster_name is not None:
                    rn = norm_name(roster_name)
                    if not rn:
                        raise AppError("Roster name cannot be empty.", 422, code="invalid_mapping")
                    if any(o["roster_norm"] == rn and o["id"] != mapping_id for o in items):
                        raise AppError("Another saved match already exists for this roster name.", 409,
                                       code="duplicate_mapping")
                    m.update(roster_name=clean_text(roster_name), roster_norm=rn)
                if employee_no is not None:
                    m["employee_no"] = norm_no(employee_no) or None
                if employee_name is not None:
                    if not clean_text(employee_name):
                        raise AppError("RosterData employee name cannot be empty.", 422, code="invalid_mapping")
                    m["employee_name"] = clean_text(employee_name)
                m["updated"] = _now()
                _write(items)
                return m
    raise AppError("Saved match not found.", 404, code="mapping_not_found")


def delete(mapping_id: str) -> None:
    with _lock:
        items = _read()
        keep = [m for m in items if m["id"] != mapping_id]
        if len(keep) == len(items):
            raise AppError("Saved match not found.", 404, code="mapping_not_found")
        _write(keep)


def mark_used(roster_norms: list[str]) -> None:
    if not roster_norms:
        return
    wanted = set(roster_norms)
    with _lock:
        items = _read()
        for m in items:
            if m["roster_norm"] in wanted:
                m["uses"] = int(m.get("uses", 0)) + 1
                m["last_used"] = _now()
        _write(items)


def resolve(saved: dict[str, Any], rd_employees: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The RosterData employee a saved match points to, if present exactly once in this workbook."""
    if saved.get("employee_no"):
        hits = [e for e in rd_employees if norm_no(e.get("employee_no")) == saved["employee_no"]]
        if len(hits) == 1:
            return hits[0]
        if hits or any(norm_no(e.get("employee_no")) for e in rd_employees):
            return None   # the workbook has employee numbers, so a name alone is not enough
    hits = [e for e in rd_employees if norm_name(e["name"]) == norm_name(saved["employee_name"])]
    return hits[0] if len(hits) == 1 else None
