"""Create next month's shift roster from an uploaded month roster - one output workbook per team roster.

Rules (rule based, no AI):

* The output is a copy of the uploaded roster sheet: same layout, columns, colours, employee order, team /
  phone columns. Only the month title, the weekday row, the day numbers, the shift cells and the head-count
  rows of the legend are rewritten. Each uploaded roster (e.g. AWS, NOC) gives its own file; they are never
  combined.
* Weekly offs: the weekdays an employee mostly had off in the uploaded month stay their weekly offs.
* Shift rotation: weeks run Sunday to Saturday. The shift codes used in the roster are put in order of login
  time (1S -> 2S -> 3S -> 1S ...). An employee continues the week of their last working day with the same
  shift and moves to the next shift every new week. Someone who worked only one shift all month keeps it.
* Leave / holidays (CL, SL, PL, CO, H, HL ...) are not carried over - those days get the planned shift.
"""
from __future__ import annotations

import calendar
import json
import re
from copy import copy
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from ..config import AppError, settings
from ..utils.files import get_upload, new_id
from . import history
from .roster_parser import SheetParse, parse_roster
from .shift_mapping import ShiftMap, norm_code

DAY_ABBR = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
DAY_FULL = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]
_MONTH_TOKEN = re.compile(      # a month name not inside another word ("NOC_Jan_Roster" counts)
    r"(?<![A-Za-z])(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|"
    r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)(?![A-Za-z])", re.IGNORECASE)
_CODE_IN_LABEL = re.compile(r"\(([A-Za-z0-9/]{1,6})\)")


def _week_start(d: date) -> date:
    """Sunday of the week (weeks run Sunday - Saturday, like the team rosters)."""
    return d - timedelta(days=(d.weekday() + 1) % 7)


def _next_month(year: int, month: int) -> tuple[int, int]:
    return (year + 1, 1) if month == 12 else (year, month + 1)


def _same_case(sample: str, text: str) -> str:
    if sample.isupper():
        return text.upper()
    if sample.islower():
        return text.lower()
    return text.capitalize() if " " not in text else text.title()


def _month_word(old: str, month: int) -> str:
    full = calendar.month_name[month]
    word = full if len(old) > 4 else (full[:4] if old.lower().startswith("sept") else full[:3])
    return _same_case(old, word)


def plan_employee(dates: list[date], codes: list[str | None], shift_map: ShiftMap, cycle: list[str],
                  new_dates: list[date]) -> tuple[list[str | None], str]:
    """Codes for next month for one employee, and how they were made (rotated / fixed / offs_only)."""
    kinds = [shift_map.classify(norm_code(c)) for c in codes]
    off_n = [0] * 7
    work_n = [0] * 7
    for d, c, k in zip(dates, codes, kinds):
        if k == "weekly_off":
            off_n[d.weekday()] += 1
        elif k == "shift":
            work_n[d.weekday()] += 1
    offs = {wd for wd in range(7) if off_n[wd] and off_n[wd] > work_n[wd]}
    work = [(d, norm_code(c)) for d, c, k in zip(dates, codes, kinds) if k == "shift"]
    if not work:
        return [("WO" if d.weekday() in offs else None) for d in new_dates], "offs_only"
    used = {c for _, c in work}
    last_day, last_shift = work[-1]
    out: list[str | None] = []
    rotate = len(used) > 1 and last_shift in cycle
    for d in new_dates:
        if d.weekday() in offs:
            out.append("WO")
        elif not rotate:
            out.append(last_shift)
        else:
            weeks = (_week_start(d) - _week_start(last_day)).days // 7
            out.append(cycle[(cycle.index(last_shift) + weeks) % len(cycle)])
    return out, ("rotated" if rotate else "fixed")


def _cycle(sp: SheetParse, shift_map: ShiftMap) -> list[str]:
    used = {norm_code(c) for e in sp.employees for c in e["codes"] if c}
    shifts = [c for c in used if shift_map.classify(c) == "shift"]

    def key(c: str) -> tuple[int, str]:
        t = shift_map.times(c)
        if not t:
            return (99 * 60, c)
        h, m = t[0].split(":")
        return (int(h) * 60 + int(m), c)
    return sorted(shifts, key=key)


def _pick_sheet(sheets: list[SheetParse]) -> SheetParse | None:
    usable = [s for s in sheets if s.detected and not s.needs_mapping and s.dates]
    return max(usable, key=lambda s: s.dates[0]) if usable else None


def _style_of(cell) -> dict[str, Any]:
    return {"font": copy(cell.font), "fill": copy(cell.fill), "border": copy(cell.border),
            "alignment": copy(cell.alignment), "number_format": cell.number_format,
            "protection": copy(cell.protection)}


def _apply_style(cell, st: dict[str, Any]) -> None:
    for k, v in st.items():
        setattr(cell, k, copy(v) if k != "number_format" else v)


def _filename(original: str, year: int, month: int) -> str:
    stem = Path(original or "Shift_Roster").stem
    tag = f"{calendar.month_abbr[month].upper()}_{year}"
    if _MONTH_TOKEN.search(stem):
        stem = _MONTH_TOKEN.sub(lambda m: _month_word(m.group(1), month), stem, count=1)
        stem = re.sub(r"(?<!\d)20\d{2}(?!\d)", str(year), stem)
        if str(year) not in stem:
            stem += f"_{year}"
    else:
        stem = f"{stem}_{tag}"
    stem = re.sub(r"[^\w\-. ()]", "_", stem).strip() or f"Shift_Roster_{tag}"
    return f"{stem}.xlsx"


def build_next_month(path: Path, sp: SheetParse, shift_map: ShiftMap, out_path: Path) -> dict[str, Any]:
    """Write next month's roster for one roster workbook. Returns a summary of what was written."""
    m = sp.mapping
    header_row, wk_row = m["header_row"], m.get("weekday_row")
    first, last = m["first_date_col"], m["last_date_col"]
    n_old = last - first + 1
    old_dates = sp.dates
    ny, nm = _next_month(old_dates[0].year, old_dates[0].month)
    new_dates = [date(ny, nm, i + 1) for i in range(calendar.monthrange(ny, nm)[1])]
    n_new = len(new_dates)
    cycle = _cycle(sp, shift_map)

    wb = load_workbook(path, keep_vba=False)
    ws = wb[sp.sheet]
    top = min(r for r in (header_row, wk_row) if r)
    bottom = ws.max_row

    # --- 1. make room: use the next columns (copying the last day column's style) or hide the extra ones
    if n_new > n_old:
        need = n_new - n_old
        right_used = any(ws.cell(r, c).value not in (None, "")
                         for r in range(1, bottom + 1) for c in range(last + 1, last + need + 1))
        if right_used:
            ws.insert_cols(last + 1, need)
            for rng in list(ws.merged_cells.ranges):
                if rng.min_col > last:
                    rng.shift(col_shift=need)
        for c in range(last + 1, last + need + 1):
            for r in range(1, bottom + 1):
                _apply_style(ws.cell(r, c), _style_of(ws.cell(r, last)))
            src_dim = ws.column_dimensions[get_column_letter(last)]
            dim = ws.column_dimensions[get_column_letter(c)]
            dim.width, dim.hidden = src_dim.width, False
    new_last = first + n_new - 1
    for c in range(first, new_last + 1):
        ws.column_dimensions[get_column_letter(c)].hidden = False
    for c in range(new_last + 1, last + 1):           # fewer days: clear and hide the left-over columns
        for r in range(top, bottom + 1):
            if ws.cell(r, c).coordinate not in ws.merged_cells:
                ws.cell(r, c).value = None
        ws.column_dimensions[get_column_letter(c)].hidden = True
    # merged title cells that spanned exactly the day columns follow the new width
    for rng in list(ws.merged_cells.ranges):
        if rng.min_row < top and rng.min_col == first and rng.max_col == last and new_last != last:
            ws.unmerge_cells(str(rng))
            ws.merge_cells(start_row=rng.min_row, start_column=first, end_row=rng.max_row, end_column=new_last)

    # --- 2. month title / any text above the header naming the month and year
    old_year = str(old_dates[0].year)
    for row in ws.iter_rows(min_row=1, max_row=top - 1):
        for cell in row:
            if isinstance(cell.value, str) and _MONTH_TOKEN.search(cell.value):
                txt = _MONTH_TOKEN.sub(lambda mm: _month_word(mm.group(1), nm), cell.value)
                cell.value = txt.replace(old_year, str(ny))
            elif isinstance(cell.value, (datetime, date)) and cell.value.month == old_dates[0].month:
                cell.value = datetime(ny, nm, 1) if isinstance(cell.value, datetime) else date(ny, nm, 1)

    # --- 3. weekday row and day numbers (same kind of value as the original cells)
    sample_hdr = ws.cell(header_row, first).value
    sample_wk = ws.cell(wk_row, first).value if wk_row else None
    for i, d in enumerate(new_dates):
        c = first + i
        if isinstance(sample_hdr, datetime):
            ws.cell(header_row, c).value = datetime(d.year, d.month, d.day)
        elif isinstance(sample_hdr, date):
            ws.cell(header_row, c).value = d
        elif isinstance(sample_hdr, str):
            ws.cell(header_row, c).value = str(d.day)
        else:
            ws.cell(header_row, c).value = d.day
        if wk_row:
            s = str(sample_wk or "MON").strip()
            word = DAY_FULL[d.weekday()] if len(s) > 3 else DAY_ABBR[d.weekday()]
            ws.cell(wk_row, c).value = _same_case(s, word.lower())

    # --- 4. shift cells: each code keeps the look (fill / font) it had in the uploaded roster
    styles: dict[str, dict[str, Any]] = {}
    spelling: dict[str, str] = {}
    for e in sp.employees:
        for i, code in enumerate(e["codes"]):
            if not code:
                continue
            cell = ws.cell(e["row"], first + i)
            key = norm_code(cell.value)
            styles.setdefault(key, _style_of(cell))
            if isinstance(cell.value, str):
                spelling.setdefault(key, cell.value.strip())
    any_shift = next((styles[c] for c in cycle if c in styles), None)
    written: dict[str, list[str | None]] = {}
    summary = {"rotated": 0, "fixed": 0, "offs_only": 0}
    for e in sp.employees:
        codes, how = plan_employee(old_dates, e["codes"], shift_map, cycle, new_dates)
        summary[how] += 1
        written[e["name"]] = codes
        for i, code in enumerate(codes):
            cell = ws.cell(e["row"], first + i)
            key = norm_code(code) if code else ""
            cell.value = spelling.get(key, code) if code else None
            st = styles.get(key) or (any_shift if code and code != "WO" else None)
            if st:
                _apply_style(cell, st)

    # --- 5. head-count rows of the legend ("First Shift(1S) ... " -> number of 1S per day)
    emp_rows = {e["row"] for e in sp.employees}
    for r in range(max(header_row, wk_row or 0) + 1, bottom + 1):
        if r in emp_rows:
            continue
        day_vals = [ws.cell(r, first + i).value for i in range(n_old)]
        filled = [v for v in day_vals if v not in (None, "")]
        if not filled or not all(isinstance(v, (int, float)) or (isinstance(v, str) and v.startswith("="))
                                 for v in filled):
            continue
        label = " ".join(str(ws.cell(r, c).value or "") for c in range(1, first))
        code = None
        mm = _CODE_IN_LABEL.search(label)
        if mm and norm_code(mm.group(1)) in written_codes(written):
            code = norm_code(mm.group(1))
        else:
            code = next((c for c in cycle if re.search(rf"\b{re.escape(c)}\b", label, re.IGNORECASE)), None)
        if not code:
            continue
        for i in range(n_new):
            cell = ws.cell(r, first + i)
            if isinstance(cell.value, str) and cell.value.startswith("="):
                continue                                   # Excel formulas recount by themselves
            cell.value = sum(1 for codes in written.values() if codes[i] and norm_code(codes[i]) == code)

    # --- 6. sheet name and other month sheets
    if _MONTH_TOKEN.search(ws.title):
        title = _MONTH_TOKEN.sub(lambda mm: _month_word(mm.group(1), nm), ws.title).replace(old_year, str(ny))
        if title not in wb.sheetnames:
            ws.title = title[:31]
    wb.active = wb.sheetnames.index(ws.title)
    wb.save(out_path)
    return {"year": ny, "month": nm, "employees": len(sp.employees), "cycle": cycle, **summary,
            "_written": written, "_dates": new_dates}


def written_codes(written: dict[str, list[str | None]]) -> set[str]:
    return {norm_code(c) for codes in written.values() for c in codes if c}


def _verify(out_path: Path, info: dict[str, Any]) -> list[str]:
    """Read the generated roster back with the normal roster reader and compare it with the plan."""
    problems: list[str] = []
    sp = _pick_sheet(parse_roster(out_path))
    if sp is None:
        return ["The generated roster could not be read back."]
    if sp.dates != info["_dates"]:
        problems.append(f"Dates read back as {sp.dates[0]} - {sp.dates[-1]}")
    got = {e["name"]: [norm_code(c) or None for c in e["codes"]] for e in sp.employees}
    for name, codes in info["_written"].items():
        want = [norm_code(c) or None for c in codes]
        if got.get(name) != want:
            problems.append(f"{name}: shift cells read back differently")
    return problems


def generate(roster_ids: list[str]) -> dict[str, Any]:
    ids = list(dict.fromkeys(i for i in roster_ids if i))
    if not ids:
        raise AppError("Upload at least one shift roster first.", 400, code="no_roster")
    settings.ensure_dirs()
    rules = history.business_rules()
    files: list[dict[str, Any]] = []
    seen: set[str] = set()
    for fid in ids:
        path, meta = get_upload(fid, "shift_roster")
        digest = path.read_bytes()
        if digest in seen:
            continue
        seen.add(digest)
        sheets = parse_roster(path, None, meta.get("filename"))
        sp = _pick_sheet(sheets)
        name = meta.get("filename") or "Shift_Roster.xlsx"
        if sp is None:
            files.append({"source_filename": name, "error":
                          "The month roster could not be read confidently; check it on the Analyze step first."})
            continue
        legend: dict[str, dict[str, str]] = {}
        for s in sheets:
            for code, t in s.legend.items():
                legend.setdefault(code, t)
        shift_map = ShiftMap(legend=legend, rules=rules)
        out_id = new_id()
        out_path = settings.output_dir / f"{out_id}.xlsx"
        info = build_next_month(path, sp, shift_map, out_path)
        problems = _verify(out_path, info)
        if problems:
            out_path.unlink(missing_ok=True)
            files.append({"source_filename": name, "error": "The next month roster failed its check: "
                          + "; ".join(problems[:3])})
            continue
        out_name = _filename(name, info["year"], info["month"])
        (settings.output_dir / f"{out_id}.json").write_text(json.dumps(
            {"output_filename": out_name, "kind": "next_month_roster", "source": name}), encoding="utf-8")
        files.append({"file_id": out_id, "filename": out_name, "source_filename": name,
                      "month": f"{calendar.month_name[info['month']]} {info['year']}",
                      "employees": info["employees"], "rotated": info["rotated"], "fixed": info["fixed"],
                      "offs_only": info["offs_only"], "rotation": " -> ".join(info["cycle"])})
    return {"files": files}


def output_name(file_id: str) -> str | None:
    p = settings.output_dir / f"{file_id}.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("output_filename")
    except (OSError, ValueError):
        return None
