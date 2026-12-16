"""Processing history (JSON file, thread-safe) and runtime-editable settings."""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from typing import Any

from ..config import AppError, settings

_lock = threading.Lock()
MAX_RECORDS = 500


def _read() -> list[dict[str, Any]]:
    path = settings.history_file
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def add_record(record: dict[str, Any]) -> dict[str, Any]:
    settings.ensure_dirs()
    record = {**record, "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    with _lock:
        items = _read()
        items.insert(0, record)
        settings.history_file.write_text(json.dumps(items[:MAX_RECORDS], indent=1), encoding="utf-8")
    return record


def list_records(limit: int = 100) -> list[dict[str, Any]]:
    with _lock:
        items = _read()[:limit]
    for it in items:
        fid = it.get("output_file_id")
        it["output_available"] = bool(fid) and (settings.output_dir / f"{fid}.xlsx").exists()
    return items


def find_record(file_id: str) -> dict[str, Any] | None:
    with _lock:
        for it in _read():
            if it.get("output_file_id") == file_id:
                return it
    return None


def stats() -> dict[str, Any]:
    items = list_records(MAX_RECORDS)
    ok = [i for i in items if i.get("status") == "Completed"]
    return {
        "runs": len(items),
        "completed": len(ok),
        "failed": len(items) - len(ok),
        "employees_updated": sum(i.get("employees_updated", 0) for i in ok),
        "last": items[0] if items else None,
    }


# ---- runtime settings ------------------------------------------------------------------------------
_EDITABLE = {"upload_ttl_hours": (1, 24 * 14), "output_retention_days": (1, 365)}


def _settings_path():
    return settings.data_dir / "settings.json"


NEXT_DAY_RULES = ("crosses_midnight", "codes")


def load_settings() -> dict[str, Any]:
    values = {"upload_ttl_hours": settings.upload_ttl_hours,
              "output_retention_days": settings.output_retention_days, "default_allow_row_insertion": False,
              # one-click automation: insert the extra rows a shift change needs (only when the workbook
              # passes the insertion safety check; the user still approves the preview first)
              "auto_insert_rows": True,
              # RosterData employees who are in none of the uploaded rosters get the general shift (2S)
              "general_shift_unrostered": True,
              # business rules (company specific, editable on the Settings page)
              "next_day_logout_rule": "crosses_midnight",
              "night_shift_codes": list(settings.night_shift_codes),
              "next_day_logout_value": settings.next_day_logout_value}
    p = _settings_path()
    if p.exists():
        try:
            values.update(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    return values


def business_rules() -> dict[str, Any]:
    cfg = load_settings()
    return {k: cfg[k] for k in ("next_day_logout_rule", "night_shift_codes", "next_day_logout_value")}


def apply_runtime(cfg: dict[str, Any]) -> None:
    settings.upload_ttl_hours = cfg["upload_ttl_hours"]
    settings.output_retention_days = cfg["output_retention_days"]
    settings.next_day_logout_value = cfg["next_day_logout_value"]
    settings.night_shift_codes = tuple(cfg["night_shift_codes"])


def save_settings(new: dict[str, Any]) -> dict[str, Any]:
    cur = load_settings()
    errors: list[str] = []
    for key, (lo, hi) in _EDITABLE.items():
        if key in new:
            try:
                v = int(new[key])
            except (TypeError, ValueError):
                errors.append(f"{key} must be a whole number")
                continue
            if not lo <= v <= hi:
                errors.append(f"{key} must be between {lo} and {hi}")
            else:
                cur[key] = v
    for key in ("default_allow_row_insertion", "auto_insert_rows", "general_shift_unrostered"):
        if key in new:
            cur[key] = bool(new[key])
    if "next_day_logout_rule" in new:
        if new["next_day_logout_rule"] not in NEXT_DAY_RULES:
            errors.append(f"next_day_logout_rule must be one of {', '.join(NEXT_DAY_RULES)}")
        else:
            cur["next_day_logout_rule"] = new["next_day_logout_rule"]
    if "night_shift_codes" in new:
        codes = [str(c).strip().upper() for c in (new["night_shift_codes"] or []) if str(c).strip()]
        cur["night_shift_codes"] = list(dict.fromkeys(codes))
    if "next_day_logout_value" in new:
        v = str(new["next_day_logout_value"] or "").strip()
        if not v or len(v) > 10:
            errors.append("next_day_logout_value must be 1-10 characters (for example Y)")
        else:
            cur["next_day_logout_value"] = v
    if cur["next_day_logout_rule"] == "codes" and not cur["night_shift_codes"]:
        errors.append("List at least one night shift code when NextDayLogout is decided by shift codes")
    if errors:
        raise AppError("Settings are invalid.", 422, details=errors, code="invalid_settings")
    settings.ensure_dirs()
    _settings_path().write_text(json.dumps(cur, indent=2), encoding="utf-8")
    apply_runtime(cur)
    return cur
