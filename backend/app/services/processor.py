"""Preview (dry run) and approved processing of the RosterData update."""
from __future__ import annotations

import hashlib
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from ..config import AppError, settings
from ..models.schemas import AnalyzeRequest, AutoRunRequest, ProcessRequest
from ..utils.files import delete_upload, new_id
from ..utils.normalize import norm_name
from . import employee_mappings, history
from ..models.schemas import PreviewRequest
from .analysis import AnalysisContext, analysis_to_api, analyze
from .matcher import MATCHED_STATUSES
from .planner import build_plan
from .updater import apply_updates
from .validator import Check, ValidationReport, validate_workbooks


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def context_for(req: AnalyzeRequest) -> AnalysisContext:
    return analyze(req.roster_file_id, req.roster_data_file_id, req.roster_mapping, req.rosterdata_mapping,
                   req.roster_file_ids, req.roster_mappings)


def preview(req: PreviewRequest) -> dict[str, Any]:
    ctx = context_for(req)
    plan = build_plan(ctx, req.manual_matches, req.selected_keys, req.allow_row_insertion)
    dry: dict[str, Any] | None = None
    if ctx.ready and plan["updates"]:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "dry_run.xlsx"
            try:
                res = apply_updates(ctx.rd_path, out, ctx.rd, plan["updates"])
                rep = validate_workbooks(ctx.rd_path, out, ctx.rd, res, ctx.shift_map,
                                         {e["key"]: e for e in ctx.employees + plan["_general_employees"]},
                                         [u["roster_key"] for u in plan["updates"]])
                dry = rep.to_api()
            except AppError as exc:
                dry = {"passed": False, "failed": 1, "warnings": 0, "stats": {},
                       "checks": [{"id": "dry_run", "title": "Dry run", "status": "fail",
                                   "details": [exc.message]}]}
    return {
        "ready": ctx.ready, "blockers": ctx.blockers,
        "plan": {k: v for k, v in plan.items() if k not in ("updates", "_general_employees")},
        "dry_run_validation": dry,
        "analysis_issues": ctx.global_issues,
    }


def process(req: ProcessRequest) -> dict[str, Any]:
    if not req.approved:
        raise AppError("The update must be approved before the workbook is generated.", 400, code="not_approved")
    ctx = context_for(req)
    if not ctx.ready:
        raise AppError("The analysis still has open items: " + " ".join(ctx.blockers), 409,
                       details=ctx.blockers, code="not_ready")
    plan = build_plan(ctx, req.manual_matches, req.selected_keys, req.allow_row_insertion)
    if req.plan_hash != plan["plan_hash"]:
        raise AppError("The data changed since the preview was generated. Please review the preview again "
                       "before approving.", 409, code="stale_preview")
    if not plan["updates"]:
        raise AppError("No employees are selected for update.", 400, code="nothing_selected")

    settings.ensure_dirs()
    out_id = new_id()
    stem = re.sub(r"[^\w\-. ]", "_", Path(ctx.rd_meta["filename"]).stem) or "RosterData"
    out_name = f"{stem}_Updated.xlsx"
    out_path = settings.output_dir / f"{out_id}.xlsx"
    backup_path = settings.backup_dir / f"{out_id}_original.xlsx"
    before = _sha256(ctx.rd_path)
    shutil.copyfile(ctx.rd_path, backup_path)                     # backup of the original workbook

    base_record = {
        "id": out_id, "roster_filename": ", ".join(ctx.roster_filenames), "rosterdata_filename": ctx.rd_meta["filename"],
        "total_employees": len(ctx.employees), "employees_matched": plan["summary"]["matched"],
    }
    try:
        res = apply_updates(ctx.rd_path, out_path, ctx.rd, plan["updates"])
        report = validate_workbooks(ctx.rd_path, out_path, ctx.rd, res, ctx.shift_map,
                                    {e["key"]: e for e in ctx.employees + plan["_general_employees"]},
                                    [u["roster_key"] for u in plan["updates"]])
    except Exception as exc:
        out_path.unlink(missing_ok=True)
        history.add_record({**base_record, "employees_updated": 0, "status": "Failed", "error": str(exc),
                            "output_file_id": None, "backup_file_id": out_id})
        raise
    untouched = Check("original_untouched", "The uploaded RosterData file was not modified (output saved separately)")
    if _sha256(ctx.rd_path) != before:
        untouched.fail("The uploaded original changed during processing")
    report.add(untouched)

    ok = report.passed
    updated = len(res.targets)
    rows_inserted = sum(n for _, n in res.insertions)
    rows_written = sum(len(t["rows"]) for t in res.targets)
    summary = {
        "roster_employees": len(ctx.employees),
        "employees_matched": plan["summary"]["matched"],
        "employees_updated": updated if ok else 0,
        "employees_skipped": len(ctx.employees) - (updated if ok else 0),
        "total_records_processed": rows_written if ok else 0,
        "rows_updated": rows_written - rows_inserted if ok else 0,
        "rows_inserted": rows_inserted if ok else 0,
        "validation_errors": sum(1 for c in report.checks if c.status == "fail"),
        "validation_warnings": sum(1 for c in report.checks if c.status == "warn"),
    }
    skipped = [{"roster_name": s["roster_name"], "reason": s["reason"]} for s in plan["skipped"]]
    skipped += [{"roster_name": e["roster_name"], "reason": ("Blocked: " + "; ".join(e["blockers"]))
                 if e["blockers"] else "Not selected for update"}
                for e in plan["employees"] if not e["selected"]]
    if not ok:
        out_path.unlink(missing_ok=True)       # never offer a file whose validation failed
    else:
        # remember the matches the user confirmed by hand so next month's roster matches automatically
        written = {u["roster_key"] for u in plan["updates"]}
        for m in plan["matching"]["matches"]:
            if m["roster_key"] in written and m["status"] == "manual" and m["matched"]:
                employee_mappings.remember(m["roster_name"], m["matched"]["employee_no"], m["matched"]["name"])
        employee_mappings.mark_used([norm_name(m["roster_name"]) for m in plan["matching"]["matches"]
                                     if m["status"] == "saved" and m["roster_key"] in written])
    history.add_record({**base_record, "employees_updated": summary["employees_updated"],
                        "employees_skipped": summary["employees_skipped"],
                        "status": "Completed" if ok else "Validation failed",
                        "output_file_id": out_id if ok else None, "output_filename": out_name if ok else None,
                        "backup_file_id": out_id, "rows_written": summary["total_records_processed"],
                        "validation_errors": summary["validation_errors"],
                        "validation_warnings": summary["validation_warnings"]})
    if ok:  # clean up the temporary uploads once the result exists
        for fid in dict.fromkeys([req.roster_file_id, *(req.roster_file_ids or [])]):
            delete_upload(fid)
        delete_upload(req.roster_data_file_id)
    return {
        "success": ok, "file_id": out_id if ok else None, "filename": out_name if ok else None,
        "summary": summary, "validation": report.to_api(), "skipped": skipped,
        "updated": [{"employee_name": t["employee_name"], "rows": t["rows"], "ranges": t["ranges"]}
                    for t in res.targets] if ok else [],
        "message": ("RosterData updated and validated. The original formatting is preserved." if ok else
                    "Validation failed - the generated workbook was discarded and is not available for download."),
    }


# ------------------------------------------------------------------------------------------------------
# One-click automation
# ------------------------------------------------------------------------------------------------------
def _col(idx: int | None) -> str | None:
    from openpyxl.utils import get_column_letter
    return get_column_letter(idx) if idx else None


def _dry_run(ctx: AnalysisContext, plan: dict[str, Any]) -> dict[str, Any] | None:
    if not (ctx.ready and plan["updates"]):
        return None
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "dry_run.xlsx"
        try:
            res = apply_updates(ctx.rd_path, out, ctx.rd, plan["updates"])
            rep = validate_workbooks(ctx.rd_path, out, ctx.rd, res, ctx.shift_map,
                                     {e["key"]: e for e in ctx.employees + plan["_general_employees"]},
                                     [u["roster_key"] for u in plan["updates"]])
            return rep.to_api()
        except AppError as exc:
            return {"passed": False, "failed": 1, "warnings": 0, "stats": {},
                    "checks": [{"id": "dry_run", "title": "Dry run", "status": "fail", "details": [exc.message]}]}


def _files_of(emp: dict[str, Any], ctx: AnalysisContext) -> list[int]:
    if not ctx.multi:
        return [0]
    teams = emp.get("teams") or []
    return [src.index for src in ctx.sources if src.team in teams]


def auto_run(req: AutoRunRequest) -> dict[str, Any]:
    """Everything the 'Analyze & Update Roster' button does before the user approves:
    read both workbooks, detect their structure, month/year, name/date columns and shift codes, match the
    employees (re-using saved approved matches), build the date ranges, validate them, build the update
    in a temporary copy of the RosterData template and validate that copy against the original.
    The final workbook is written by /api/process once the user approves this preview."""
    ctx = context_for(req)
    cfg = history.load_settings()
    allow_insertion = bool(cfg.get("auto_insert_rows", True)) and not ctx.rd.insertion_blockers
    if req.allow_row_insertion is not None:
        allow_insertion = req.allow_row_insertion and not ctx.rd.insertion_blockers
    plan = build_plan(ctx, req.manual_matches, req.selected_keys, allow_insertion)
    dry = _dry_run(ctx, plan)

    usable = [s for s in ctx.sheets if s.include and s.detected and not s.needs_mapping]
    sheets_api = []
    team_of = {id(sp): src for src in ctx.sources for sp in src.sheets}
    for s in ctx.sheets:
        if not (s.detected or s.include or s.needs_mapping and s.mapping):
            continue
        m = s.mapping or {}
        src = team_of.get(id(s))
        sheets_api.append({
            "sheet": f"{src.team} · {s.sheet}" if ctx.multi and src else s.sheet,
            "team": src.team if src else None, "filename": src.meta["filename"] if src else None,
            "used": s in usable, "needs_mapping": s.needs_mapping,
            "month": m.get("month"), "year": m.get("year"),
            "period": ({"start": s.dates[0].isoformat(), "end": s.dates[-1].isoformat()} if s.dates else None),
            "period_source": s.period_source,
            "name_column": _col(m.get("name_col")), "name_header": s.name_header,
            "id_column": _col(m.get("id_col")),
            "date_columns": (f"{_col(m.get('first_date_col'))}–{_col(m.get('last_date_col'))}"
                             if m.get("first_date_col") and m.get("last_date_col") else None),
            "header_row": m.get("header_row"), "weekday_row": m.get("weekday_row"),
            "employees": len(s.employees), "legend_codes": sorted(s.legend),
            "issues": s.issues,
        })
    rd = ctx.rd
    api_an = analysis_to_api(ctx)
    codes = api_an["roster"]["codes"]
    unknown = [c["code"] for c in codes if c["type"] == "unknown"]
    unmapped = [c["code"] for c in codes if c["type"] == "shift" and not c["login"]]

    matches = plan["matching"]["matches"]
    matched = [m for m in matches if m["status"] in MATCHED_STATUSES]
    review = [{"roster_key": m["roster_key"], "roster_name": m["roster_name"], "status": m["status"],
               "message": m["message"], "candidates": m["candidates"]}
              for m in matches if m["status"] in ("suggested", "ambiguous")]
    selected = [e for e in plan["employees"] if e["selected"]]
    blocked = [e for e in plan["employees"] if e["status"] == "blocked"]
    date_ranges = sum(e["range_count"] for e in selected)
    n_saved = sum(1 for m in matches if m["status"] == "saved")
    n_id = sum(1 for m in matches if m["message"] == "Employee ID match")
    layout_ok = bool(usable) and not rd.needs_mapping
    can_approve = ctx.ready and bool(plan["updates"]) and bool(dry and dry["passed"])

    def step(label: str, status: str, detail: str) -> dict[str, str]:
        return {"label": label, "status": status, "detail": detail}

    months = sorted({f"{s['month']:02d}/{s['year']}" for s in sheets_api if s["used"] and s["month"]})
    steps = [
        step("Read all workbooks" if ctx.multi else "Read both workbooks", "done",
             f"{len(ctx.sources)} roster file(s): {', '.join(ctx.roster_filenames)} · template {ctx.rd_meta['filename']}"
             if ctx.multi else f"{ctx.roster_meta['filename']} · {ctx.rd_meta['filename']}"),
        step("Identify workbook structure", "done" if layout_ok else "error",
             (f"{len(usable)} roster sheet(s) usable across {len(ctx.sources)} team roster(s), "
              f"{len(ctx.employees)} employees combined" if ctx.multi else f"{len(usable)} roster sheet(s) usable")
             + f"; RosterData sheet '{rd.sheet}', header row {rd.header_row}"
             if layout_ok else "Layout could not be identified confidently - confirm the column mapping"),
        step("Detect month and year", "done" if months else "error",
             ", ".join(months) if months else "Month / year not determined"),
        step("Detect employee name columns", "done" if usable else "error",
             "; ".join(f"{s['sheet']}: column {s['name_column']}" + (f" ({s['name_header']})" if s['name_header'] else "")
                       for s in sheets_api if s["used"]) or "Not found"),
        step("Detect date columns", "done" if usable else "error",
             "; ".join(f"{s['sheet']}: {s['date_columns']} (row {s['header_row']})" for s in sheets_api if s["used"])
             or "Not found"),
        step("Identify shift codes", "warning" if (unknown or unmapped) else "done",
             f"{len(codes)} code(s)" + (f"; needs review: {', '.join(unknown + unmapped)}" if unknown or unmapped else "")),
        step("Match employees", "done" if matched else "warning",
             f"{len(matched)} of {len(ctx.employees)} matched" + (f"; {len(review)} need review" if review else "")
             + (f"; {plan['summary']['general_shift']} RosterData employee(s) not in any roster get general shift 2S"
                if plan["summary"]["general_shift"] else "")),
        step("Reuse saved approved mappings", "done",
             f"{n_saved} saved match(es) applied" + (f", {n_id} matched by employee ID" if n_id else "")),
        step("Identify date ranges", "done" if date_ranges else "warning", f"{date_ranges} date range(s)"),
        step("Validate shift details", "warning" if blocked else "done",
             f"{len(blocked)} employee(s) need attention" if blocked else "All matched employees are valid"),
        step("Generate update preview", "done" if plan["rows"] else "warning",
             f"{plan['summary']['rows_to_update']} row(s) to update, {plan['summary']['rows_to_insert']} to insert"),
        step("Validate the changes", ("done" if dry and dry["passed"] else "error") if dry else "skipped",
             (f"Dry run: {sum(1 for c in dry['checks'] if c['status'] == 'pass')} checks passed, {dry['failed']} failed"
              if dry else "Nothing to validate")),
        step("Update RosterData into a separate output file", "pending" if can_approve else "skipped",
             "Waiting for your approval" if can_approve else "Not possible yet"),
        step("Generate the final downloadable workbook", "pending" if can_approve else "skipped",
             "Waiting for your approval" if can_approve else "Not possible yet"),
    ]
    return {
        "ready": ctx.ready, "can_approve": can_approve, "blockers": ctx.blockers,
        "needs_mapping": not layout_ok or any(s.include and s.needs_mapping for s in ctx.sheets),
        "allow_row_insertion": allow_insertion,
        "steps": steps,
        "detection": {
            "roster": {"filename": ", ".join(ctx.roster_filenames), "sheets": sheets_api,
                       "files": [{"file_id": src.file_id, "filename": src.meta["filename"], "team": src.team,
                                  "employees": sum(1 for e in ctx.employees
                                                   if src.index in _files_of(e, ctx)),
                                  "sheets_used": sum(1 for sp in src.sheets if sp in usable)}
                                 for src in ctx.sources]},
            "rosterdata": {"filename": ctx.rd_meta["filename"], "sheet": rd.sheet, "header_row": rd.header_row,
                           "columns": {f: f"{_col(c)} ({rd.headers.get(c, '')})" for f, c in rd.columns.items()},
                           "missing_columns": api_an["rosterdata"]["missing_columns"],
                           "employees": len(rd.employees), "needs_mapping": rd.needs_mapping,
                           "insertion_blockers": rd.insertion_blockers, "issues": rd.issues},
            "codes": codes,
            "legend_conflicts": api_an["roster"]["legend_conflicts"],
        },
        "stats": {
            "employees_detected": len(ctx.employees), "employees_matched": len(matched),
            "roster_files": len(ctx.sources),
            "multi_team_employees": sum(1 for e in ctx.employees if e.get("multi_team")),
            "employees_selected": len(selected),
            "employees_skipped": len(ctx.employees) - sum(1 for e in selected if e["match_status"] != "general"),
            "general_shift_employees": plan["summary"]["general_shift"],
            "date_ranges": date_ranges,
            "validation_errors": (dry["failed"] if dry else 0) + len(ctx.blockers),
            "rows_to_update": plan["summary"]["rows_to_update"], "rows_to_insert": plan["summary"]["rows_to_insert"],
        },
        "review": review,
        "rosterdata_employees": [{"employee_key": e["key"], "employee_no": e["employee_no"], "name": e["name"]}
                                 for e in rd.employees],
        "plan": {k: v for k, v in plan.items() if k not in ("updates", "_general_employees")},
        "dry_run_validation": dry,
        "issues": ctx.global_issues,
    }
