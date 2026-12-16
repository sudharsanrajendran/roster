"""Builds the update plan that is shown in the preview and later executed by the updater.

The plan is a pure function of (roster, RosterData, manual matches, selection, options): no file is
touched. ``plan_hash`` fingerprints the exact set of changes so that /api/process can verify that the
administrator approved precisely what was previewed.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from typing import Any

from .analysis import AnalysisContext
from . import employee_mappings, history
from .matcher import MATCHED_STATUSES, match_employees
from .rosterdata_inspector import FIELDS, FULL_DAYS
from .shift_mapping import ShiftMap


def _previous_shift(snapshot: dict[str, Any] | None, shift_map: ShiftMap) -> str:
    if not snapshot or not snapshot["has_data"]:
        return "—"
    login, logout = snapshot["login_time"], snapshot["logout_time"]
    if not (login or logout):
        return "—"
    code = shift_map.code_for_times(login or None, logout or None)
    return code or f"{login or '?'}–{logout or '?'}"


def _allowed_name(day: str, allowed: list[str] | None) -> str | None:
    """Spelling of ``day`` that the template's drop-down accepts (None if it accepts none)."""
    if not allowed:
        return day
    for a in allowed:
        if a.lower() == day.lower() or a.lower() == day[:3].lower():
            return a
    return None


GENERAL_SHIFT = "2S"
GENERAL_WEEKLY_OFF = (5, 6)   # Saturday, Sunday (date.weekday())
GENERAL_PREFIX = "general:"


def _general_shift_employees(ctx: AnalysisContext, matching: dict[str, Any]) -> list[dict[str, Any]]:
    """RosterData employees that are in no uploaded roster get the general shift (2S, Saturday/Sunday off)
    for the whole roster period.

    An employee who is matched, or who is a candidate of any roster name (a suggestion the user may still
    confirm, an ambiguous or ignored name), is never given the general shift.
    """
    periods = [e["period"] for e in ctx.employees if e.get("period")]
    if not periods or not history.load_settings().get("general_shift_unrostered", True):
        return []
    start = min(date.fromisoformat(p["start"]) for p in periods)
    end = max(date.fromisoformat(p["end"]) for p in periods)
    taken = {m["matched"]["employee_key"] for m in matching["matches"] if m["matched"]}
    taken |= {c["employee_key"] for m in matching["matches"] for c in m["candidates"]}
    times = ctx.shift_map.times(GENERAL_SHIFT)
    days, d = [], start
    while d <= end:
        off = d.weekday() in GENERAL_WEEKLY_OFF
        days.append((d.isoformat(), "WO" if off else GENERAL_SHIFT, "weekly_off" if off else "shift"))
        d += timedelta(days=1)
    work = sum(1 for x in days if x[2] == "shift")
    off_names = [FULL_DAYS[w] for w in sorted(GENERAL_WEEKLY_OFF, key=lambda w: (w + 1) % 7)]  # Sunday first
    out = []
    for e in ctx.rd.employees:
        if e["key"] in taken:
            continue
        blockers = [] if times else [f"No login/logout time is mapped for shift code '{GENERAL_SHIFT}'"]
        out.append({
            "key": GENERAL_PREFIX + e["key"], "name": e["name"], "duplicate": False,
            "period": {"start": start.isoformat(), "end": end.isoformat()},
            "ranges": [{
                "shift": GENERAL_SHIFT, "start": start.isoformat(), "end": end.isoformat(),
                "weekly_off": off_names, "weekly_off_weekdays": list(GENERAL_WEEKLY_OFF),
                "work_days": work, "off_days": len(days) - work,
                "login": times[0] if times else None, "logout": times[1] if times else None,
                "mapped": times is not None, "time_source": "general",
                "next_day_logout": ctx.shift_map.next_day_logout(GENERAL_SHIFT),
                "notes": ["Not in any uploaded roster - general shift applied"], "exceptions": [],
            }],
            "issues": [{"level": "info", "message": "Not in any uploaded roster: general shift "
                        f"{GENERAL_SHIFT} with Saturday/Sunday off for the roster period"}],
            "blockers": blockers,
            "_days": days, "_shift_map": ctx.shift_map, "_rd_key": e["key"],
        })
    return out


def build_plan(ctx: AnalysisContext, manual: dict[str, str] | None, selected: list[str] | None,
               allow_insertion: bool) -> dict[str, Any]:
    matching = match_employees(ctx.employees, ctx.rd.employees, manual, employee_mappings.by_roster_name())
    general = _general_shift_employees(ctx, matching)
    emp_by_key = {e["key"]: e for e in ctx.employees + general}
    general_matches = [{"roster_key": g["key"], "roster_name": g["name"], "status": "general",
                        "matched": {"employee_key": g["_rd_key"]}, "candidates": [], "message": ""}
                       for g in general]
    rd_by_key = {e["key"]: e for e in ctx.rd.employees}
    cols = ctx.rd.columns
    weekday_lists = ctx.rd.writer.get("weekday_lists", {})
    sel = set(selected) if selected is not None else None

    plan_employees: list[dict[str, Any]] = []
    preview_rows: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    updates: list[dict[str, Any]] = []
    global_warnings: list[str] = []

    if ctx.rd.insertion_blockers:
        global_warnings.append("Row insertion is not possible in this workbook: "
                               + "; ".join(ctx.rd.insertion_blockers))
    for f in ("login_noshow", "logout_noshow", "next_day_logout"):
        if f not in cols:
            global_warnings.append(f"RosterData has no '{f.replace('_', ' ')}' column, so that business rule "
                                   "cannot be applied")

    for m in matching["matches"] + general_matches:
        r_emp = emp_by_key[m["roster_key"]]
        if m["status"] not in MATCHED_STATUSES + ("general",):
            labels = {"not_found": "Not found in RosterData", "suggested": "Needs match confirmation",
                      "ambiguous": "Ambiguous - needs manual match", "ignored": "Ignored"}
            skipped.append({"roster_key": m["roster_key"], "roster_name": m["roster_name"],
                            "status": m["status"], "reason": labels.get(m["status"], m["status"]) +
                            (": " + m["message"] if m["message"] else "")})
            continue
        rd_emp = rd_by_key[m["matched"]["employee_key"]]
        rows = rd_emp["rows"]
        ranges = r_emp["ranges"]
        blockers = list(r_emp["blockers"])
        warnings = [i["message"] for i in r_emp["issues"] if i["level"] in ("warning",)]
        infos = [i["message"] for i in r_emp["issues"] if i["level"] == "info"]
        n_rows, n_ranges = len(rows), len(ranges)

        if n_ranges and n_ranges < n_rows:
            blockers.append(f"RosterData already has {n_rows} rows for this employee but the roster needs "
                            f"{n_ranges}; updating would require deleting rows, which is never done automatically")
        need_insert = max(0, n_ranges - n_rows)
        if need_insert:
            if ctx.rd.insertion_blockers:
                blockers.append("Needs " + f"{need_insert} extra row(s) but insertion is unsafe: "
                                + "; ".join(ctx.rd.insertion_blockers))
            elif not allow_insertion:
                blockers.append(f"Needs {need_insert} extra row(s) for shift changes; approve row insertion to "
                                "continue")
        for snap in rows:
            if snap["formula_cells"]:
                blockers.append(f"Row {snap['row']} has formulas in cells that would be overwritten "
                                f"({', '.join(snap['formula_cells'])})")
        for rg in ranges:
            for i, day in enumerate(rg["weekly_off"], start=1):
                if i > 3:
                    break
                fld = f"weekly_off{i}"
                if fld in cols and _allowed_name(day, weekday_lists.get(fld)) is None:
                    blockers.append(f"'{day}' is not accepted by the drop-down of {fld.replace('_', ' ')}")
            if rg["weekly_off"] and "weekly_off1" not in cols:
                warnings.append("Weekly-off columns not found; weekly offs were not written")
        overwrite = [s for s in rows[:n_ranges] if s["has_data"]]
        if overwrite:
            warnings.append(f"Existing roster values in row(s) {', '.join(str(s['row']) for s in overwrite)} "
                            "will be replaced")
        blockers = list(dict.fromkeys(blockers))

        status = "blocked" if blockers else ("insert" if need_insert else "ready")
        is_selected = (sel is None and status != "blocked") or (sel is not None and m["roster_key"] in sel)
        if status == "blocked":
            is_selected = False
        emp_plan = {
            "roster_key": m["roster_key"], "roster_name": m["roster_name"],
            "employee_key": rd_emp["key"], "employee_no": rd_emp["employee_no"], "employee_name": rd_emp["name"],
            "match_status": m["status"], "status": status, "selected": is_selected,
            "existing_rows": [s["row"] for s in rows], "range_count": n_ranges, "rows_to_insert": need_insert,
            "blockers": blockers, "warnings": warnings, "info": infos,
            "period": r_emp["period"],
        }
        plan_employees.append(emp_plan)

        for i, rg in enumerate(ranges):
            snap = rows[i] if i < n_rows else None
            preview_rows.append({
                "roster_key": m["roster_key"], "employee_no": rd_emp["employee_no"],
                "employee_name": rd_emp["name"], "roster_name": m["roster_name"],
                "previous_shift": _previous_shift(snap, ctx.shift_map) if snap else "— (new row)",
                "new_shift": rg["shift"], "login": rg["login"], "logout": rg["logout"],
                "start_date": rg["start"], "end_date": rg["end"], "weekly_off": rg["weekly_off"],
                "next_day_logout": rg["next_day_logout"],
                "target_row": snap["row"] if snap else None,
                "action": "update" if snap else "insert",
                "status": ("Needs review" if status == "blocked" else
                           ("Ready - row will be inserted" if not snap else "Ready to update")),
                "state": status if status == "blocked" else ("insert" if not snap else "ready"),
                "selected": is_selected,
                "notes": rg["notes"],
            })
        if is_selected:
            updates.append({
                "roster_key": m["roster_key"], "employee_key": rd_emp["key"], "employee_name": rd_emp["name"],
                "existing_rows": [s["row"] for s in rows],
                "ranges": [{k: rg[k] for k in ("shift", "start", "end", "weekly_off", "login", "logout",
                                               "next_day_logout")} for rg in ranges],
            })

    fingerprint = {
        "roster": ctx.roster_meta["file_id"], "rosterdata": ctx.rd_meta["file_id"],
        "sheet": ctx.rd.sheet, "allow_insertion": allow_insertion,
        "updates": sorted(updates, key=lambda u: u["roster_key"]),
        "shift_codes": sorted((c["code"], c["login"], c["logout"]) for c in ctx.shift_map.codes),
    }
    plan_hash = hashlib.sha256(json.dumps(fingerprint, sort_keys=True, default=str).encode()).hexdigest()

    ready_emps = [e for e in plan_employees if e["status"] != "blocked"]
    summary = {
        "roster_employees": len(ctx.employees),
        "matched": sum(1 for e in plan_employees if e["match_status"] != "general"),
        "general_shift": sum(1 for e in plan_employees if e["match_status"] == "general"),
        "ready": len(ready_emps),
        "selected": sum(1 for e in plan_employees if e["selected"]),
        "blocked": sum(1 for e in plan_employees if e["status"] == "blocked"),
        "not_matched": len(skipped),
        "rows_to_update": sum(1 for r in preview_rows if r["selected"] and r["action"] == "update"),
        "rows_to_insert": sum(1 for r in preview_rows if r["selected"] and r["action"] == "insert"),
        "rosterdata_employees": len(ctx.rd.employees),
        "validation_warnings": sum(len(e["warnings"]) + len(e["blockers"]) for e in plan_employees)
        + len(global_warnings),
    }
    return {
        "plan_hash": plan_hash, "employees": plan_employees, "rows": preview_rows, "skipped": skipped,
        "updates": updates, "matching": matching, "warnings": global_warnings, "summary": summary,
        "_general_employees": general,
        "allow_insertion": allow_insertion,
        "writes": [f for f in FIELDS if f in cols and f not in ("employee_no", "employee_name", "login_office",
                                                               "logout_office")],
        "weekday_names": FULL_DAYS,
    }
