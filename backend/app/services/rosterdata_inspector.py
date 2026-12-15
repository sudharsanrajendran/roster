"""Dynamic inspection of the RosterData upload template.

Locates (without assuming positions) the worksheet, the header row and every column the engine may
read or write, learns *how* dates / times / weekdays are stored in the template (text vs real
dates, allowed weekday names ...), lists the employee rows and runs a pre-flight check that decides
whether extra rows can be inserted without disturbing anything else in the workbook.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter, range_boundaries
from openpyxl.worksheet.worksheet import Worksheet

from ..utils.normalize import clean_text, norm_header, norm_name

FIELDS = [
    "employee_no", "employee_name", "from_date", "to_date", "login_office", "logout_office",
    "login_time", "logout_time", "login_noshow", "logout_noshow", "next_day_logout",
    "weekly_off1", "weekly_off2", "weekly_off3",
]
REQUIRED = ["employee_name", "from_date", "to_date"]
LABELS = {
    "employee_no": "Employee No", "employee_name": "Employee Name", "from_date": "From Date",
    "to_date": "To Date", "login_office": "Login Office Location", "logout_office": "Logout Office Location",
    "login_time": "Login Time", "logout_time": "Logout Time", "login_noshow": "Login No Show",
    "logout_noshow": "Logout No Show", "next_day_logout": "Next Day Logout", "weekly_off1": "Weekly Off 1",
    "weekly_off2": "Weekly Off 2", "weekly_off3": "Weekly Off 3",
}
_EXACT = {
    "employee_no": {"employeeno", "empno", "employeeid", "empid", "employeenumber", "empcode", "employeecode",
                    "employeeno*", "associateid", "associateno", "staffid", "staffno", "resourceid", "psno",
                    "empnumber", "employeeidno", "id"},
    "employee_name": {"employeename", "empname", "name", "employee", "associatename", "resourcename",
                      "staffname", "engineername", "fullname", "employeefullname", "teammember", "membername",
                      "agentname"},
    "from_date": {"fromdate", "startdate", "datefrom", "from", "effectivefrom", "validfrom", "fromdt", "startdt",
                  "rosterfrom", "rosterstartdate", "periodfrom"},
    "to_date": {"todate", "enddate", "dateto", "to", "effectiveto", "validto", "todt", "enddt", "rosterto",
                "rosterenddate", "periodto"},
    "login_office": {"loginofficelocation", "loginoffice", "loginlocation", "pickuplocation"},
    "logout_office": {"logoutofficelocation", "logoutoffice", "logoutlocation", "droplocation"},
    "login_time": {"logintime", "shiftstart", "shiftstarttime", "starttime", "intime", "shiftin"},
    "logout_time": {"logouttime", "shiftend", "shiftendtime", "endtime", "outtime", "shiftout"},
    "weekly_off1": {"weeklyoff1", "weekoff1", "weeklyoffday1", "wo1", "weekoffday1", "off1"},
    "weekly_off2": {"weeklyoff2", "weekoff2", "weeklyoffday2", "wo2", "weekoffday2", "off2"},
    "weekly_off3": {"weeklyoff3", "weekoff3", "weeklyoffday3", "wo3", "weekoffday3", "off3"},
}
_PREFIX = {"login_noshow": "loginnoshow", "logout_noshow": "logoutnoshow", "next_day_logout": "nextdaylogout",
           "login_time": "logintime", "logout_time": "logouttime"}
FULL_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def match_header(header: Any) -> tuple[str | None, float]:
    h = norm_header(header)
    if not h:
        return None, 0.0
    for fld, words in _EXACT.items():
        if h in words:
            return fld, 1.0
    for fld, prefix in _PREFIX.items():
        if h.startswith(prefix):
            return fld, 0.95
    return None, 0.0


def _col_letter(c: int) -> str:
    return get_column_letter(c)


def _py_date_format(pattern: str) -> str:
    p = pattern.replace("yyyy", "%Y").replace("YYYY", "%Y").replace("yy", "%y")
    p = re.sub(r"dd", "%d", p, flags=re.I)
    p = re.sub(r"mm", "%m", p, flags=re.I)
    return p


def _py_time_format(pattern: str) -> str:
    p = re.sub(r"HH", "%H", pattern, flags=re.I)
    p = re.sub(r"mm|mi", "%M", p, flags=re.I)
    p = re.sub(r"ss", "%S", p, flags=re.I)
    return p


@dataclass
class RosterDataInfo:
    sheet: str = ""
    header_row: int = 0
    columns: dict[str, int] = field(default_factory=dict)
    column_confidence: dict[str, float] = field(default_factory=dict)
    headers: dict[int, str] = field(default_factory=dict)
    first_data_row: int = 0
    last_data_row: int = 0
    max_col: int = 0
    needs_mapping: bool = False
    issues: list[dict[str, str]] = field(default_factory=list)
    employees: list[dict[str, Any]] = field(default_factory=list)
    writer: dict[str, Any] = field(default_factory=dict)
    insertion_blockers: list[str] = field(default_factory=list)
    candidate_sheets: list[str] = field(default_factory=list)

    def issue(self, level: str, msg: str) -> None:
        self.issues.append({"level": level, "message": msg})

    def to_api(self) -> dict[str, Any]:
        return {
            "sheet": self.sheet,
            "header_row": self.header_row,
            "first_data_row": self.first_data_row,
            "last_data_row": self.last_data_row,
            "columns": {f: {"index": c, "letter": _col_letter(c), "header": self.headers.get(c, ""),
                            "confidence": self.column_confidence.get(f, 0)} for f, c in self.columns.items()},
            "missing_columns": [f for f in FIELDS if f not in self.columns],
            "required_missing": [f for f in REQUIRED if f not in self.columns],
            "needs_mapping": self.needs_mapping,
            "employee_count": len(self.employees),
            "row_count": sum(len(e["rows"]) for e in self.employees),
            "issues": self.issues,
            "writer": {k: v for k, v in self.writer.items() if k != "weekday_lists"},
            "insertion_blockers": self.insertion_blockers,
            "candidate_sheets": self.candidate_sheets,
            "headers": [{"index": c, "letter": _col_letter(c), "header": h} for c, h in sorted(self.headers.items())],
        }


# ---------------------------------------------------------------------------------------------
def _find_header(ws: Worksheet) -> tuple[int, dict[int, tuple[str, float]]]:
    best_row, best = 0, {}
    for r in range(1, min(ws.max_row, 40) + 1):
        found: dict[int, tuple[str, float]] = {}
        used: set[str] = set()
        for c in range(1, ws.max_column + 1):
            fld, conf = match_header(ws.cell(r, c).value)
            if fld and fld not in used:
                found[c] = (fld, conf)
                used.add(fld)
        if len(found) > len(best) or (len(found) == len(best) and found and not best_row):
            best_row, best = r, found
    return best_row, best


def _dv_list(ws: Worksheet, col: int, row: int) -> list[str] | None:
    for dv in ws.data_validations.dataValidation:
        if dv.type != "list" or not dv.formula1:
            continue
        for rng in str(dv.sqref).split():
            try:
                c1, r1, c2, r2 = range_boundaries(rng)
            except ValueError:
                continue
            if c1 <= col <= c2 and r1 <= row <= r2:
                f = dv.formula1.strip()
                if f.startswith('"') and f.endswith('"'):
                    return [x.strip() for x in f[1:-1].split(",") if x.strip()]
    return None


def _learn_writer(ws: Worksheet, info: RosterDataInfo) -> None:
    hdr, first = info.header_row, info.first_data_row

    def comment(col: int) -> str:
        cell = ws.cell(hdr, col)
        return (cell.comment.text if cell.comment else "") or ""

    def sample(col: int) -> list[Any]:
        vals = []
        for r in range(first, info.last_data_row + 1):
            v = ws.cell(r, col).value
            if v not in (None, ""):
                vals.append((v, ws.cell(r, col).number_format))
        return vals

    w: dict[str, Any] = {}
    for fld in ("from_date", "to_date"):
        col = info.columns.get(fld)
        if not col:
            continue
        cm = comment(col).lower()
        s = sample(col)
        mode, fmt, nf = "text", "%d/%m/%Y", None
        m = re.search(r"\b([dmy]{2,4}[/\-.][dmy]{2,4}[/\-.][dmy]{2,4})\b", cm)
        if m:
            fmt = _py_date_format(m.group(1))
        if s:
            v, nf0 = s[0]
            if isinstance(v, (datetime, date)):
                mode, nf = "date", nf0
            elif isinstance(v, str):
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v.strip()):
                    fmt = "%Y-%m-%d"
                elif re.fullmatch(r"\d{2}/\d{2}/\d{4}", v.strip()):
                    fmt = "%d/%m/%Y" if not m else fmt
        elif "text" not in cm and cm and "date" in cm:
            mode = "text"
        w[fld] = {"mode": mode, "format": fmt, "number_format": nf,
                  "source": "column comment" if m else ("existing values" if s else "default")}
    for fld in ("login_time", "logout_time"):
        col = info.columns.get(fld)
        if not col:
            continue
        cm = comment(col)
        s = sample(col)
        mode, fmt = "text", "%H:%M"
        m = re.search(r"(HH[:.]mm(?:[:.]ss)?)", cm, flags=re.I)
        if m:
            fmt = _py_time_format(m.group(1))
        nf = None
        if s:
            v, nf0 = s[0]
            if isinstance(v, (time, datetime)):
                mode, nf = "time", nf0
        w[fld] = {"mode": mode, "format": fmt, "number_format": nf,
                  "source": "column comment" if m else ("existing values" if s else "default")}
    names: dict[str, list[str] | None] = {}
    for i in (1, 2, 3):
        col = info.columns.get(f"weekly_off{i}")
        if col:
            names[f"weekly_off{i}"] = _dv_list(ws, col, first)
    w["weekday_lists"] = names
    info.writer = w


def _has_cell_ref(formula: Any) -> bool:
    """True if a formula contains an A1-style cell reference (string literals are ignored)."""
    text = re.sub(r'"[^"]*"', "", str(formula))
    return bool(re.search(r"\$?[A-Za-z]{1,3}\$?\d+", text))


def insertion_blockers(wb, ws: Worksheet, first_data_row: int) -> list[str]:
    """Reasons why inserting rows in the data region could disturb something else."""
    reasons: list[str] = []
    if ws.tables:
        reasons.append("the worksheet contains Excel tables")
    if any(getattr(h, "ref", None) and ws[h.ref].row >= first_data_row for h in ws._hyperlinks):
        reasons.append("hyperlinks exist in or below the data region")
    for rng in ws.merged_cells.ranges:
        if rng.max_row >= first_data_row:
            reasons.append("merged cells exist in or below the data region")
            break
    if ws.freeze_panes:
        m = re.search(r"(\d+)", ws.freeze_panes)
        if m and int(m.group(1)) > first_data_row:
            reasons.append("frozen panes are positioned inside the data region")
    for row in ws.iter_rows():
        if any(isinstance(c.value, str) and c.value.startswith("=") for c in row):
            reasons.append("formulas exist on the RosterData worksheet")
            break
    for cf in ws.conditional_formatting:
        if any(_has_cell_ref(f) for rule in cf.rules for f in (rule.formula or [])):
            reasons.append("conditional formatting rules that refer to cells exist on the RosterData worksheet")
            break
    for dv in ws.data_validations.dataValidation:
        if any(_has_cell_ref(f) for f in (dv.formula1, dv.formula2) if f):
            reasons.append("a data validation refers to cells on the RosterData worksheet")
            break
    title = ws.title
    for other in wb.worksheets:
        if other is ws:
            continue
        hit = False
        for row in other.iter_rows():
            for c in row:
                if isinstance(c.value, str) and c.value.startswith("=") and (
                        f"'{title}'!" in c.value or f"{title}!" in c.value):
                    hit = True
                    break
            if hit:
                break
        if hit:
            reasons.append(f"formulas on sheet '{other.title}' reference the RosterData worksheet")
            break
    for name, dn in wb.defined_names.items():
        if dn.attr_text and title in dn.attr_text:
            reasons.append(f"defined name '{name}' references the RosterData worksheet")
    for name, dn in ws.defined_names.items():
        if name not in ("_xlnm.Print_Area", "_xlnm.Print_Titles") and dn.attr_text:
            reasons.append(f"defined name '{name}' references the RosterData worksheet")
    return list(dict.fromkeys(reasons))


def inspect_rosterdata(path: Path, overrides: dict[str, Any] | None = None) -> RosterDataInfo:
    overrides = overrides or {}
    wb = load_workbook(path, keep_vba=False)
    info = RosterDataInfo()
    visible = [ws for ws in wb.worksheets if ws.sheet_state == "visible"]
    info.candidate_sheets = [ws.title for ws in visible]

    # choose worksheet
    target: Worksheet | None = None
    if overrides.get("sheet") and overrides["sheet"] in wb.sheetnames:
        target = wb[overrides["sheet"]]
    else:
        scored = []
        for ws in visible:
            row, found = _find_header(ws)
            scored.append((len(found), ws, row, found))
        scored.sort(key=lambda x: -x[0])
        if scored and scored[0][0] >= 3:
            target = scored[0][1]
    if target is None:
        info.needs_mapping = True
        info.issue("error", "No worksheet with a recognisable RosterData header row was found")
        return info
    info.sheet = target.title

    # header + columns
    if overrides.get("header_row"):
        info.header_row = int(overrides["header_row"])
        found = {}
        for c in range(1, target.max_column + 1):
            fld, conf = match_header(target.cell(info.header_row, c).value)
            if fld and fld not in [v[0] for v in found.values()]:
                found[c] = (fld, conf)
    else:
        info.header_row, found = _find_header(target)
    for c, (fld, conf) in found.items():
        info.columns[fld] = c
        info.column_confidence[fld] = conf
    for fld, c in (overrides.get("columns") or {}).items():
        if fld in FIELDS and c:
            info.columns[fld] = int(c)
            info.column_confidence[fld] = 1.0
    info.max_col = target.max_column
    for c in range(1, target.max_column + 1):
        v = target.cell(info.header_row, c).value if info.header_row else None
        info.headers[c] = clean_text(v)
    missing = [f for f in REQUIRED if f not in info.columns]
    if missing:
        info.needs_mapping = True
        info.issue("error", "Could not identify required column(s): " + ", ".join(LABELS[m] for m in missing))
    for f in ("login_time", "logout_time", "login_noshow", "logout_noshow", "next_day_logout", "weekly_off1"):
        if f not in info.columns:
            info.issue("warning", f"Column '{LABELS[f]}' was not found; it will not be written")
    if info.needs_mapping and not info.columns.get("employee_name"):
        return info

    # employees
    info.first_data_row = info.header_row + 1
    info.last_data_row = target.max_row
    name_c = info.columns.get("employee_name")
    no_c = info.columns.get("employee_no")
    groups: dict[str, dict[str, Any]] = {}
    last_real = info.header_row
    for r in range(info.first_data_row, target.max_row + 1):
        name = clean_text(target.cell(r, name_c).value) if name_c else ""
        emp_no = clean_text(target.cell(r, no_c).value) if no_c else ""
        if not name and not emp_no:
            continue
        last_real = r
        key = emp_no or f"name:{norm_name(name)}"
        g = groups.setdefault(key, {"key": key, "employee_no": emp_no, "name": name, "rows": []})
        g["rows"].append(_snapshot(target, r, info))
    info.last_data_row = max(last_real, info.header_row)
    info.employees = list(groups.values())
    if no_c:
        by_no: dict[str, set[str]] = {}
        for e in info.employees:
            by_no.setdefault(e["employee_no"], set()).add(norm_name(e["name"]))
    _learn_writer(target, info)
    info.insertion_blockers = insertion_blockers(wb, target, info.first_data_row)
    return info


def _snapshot(ws: Worksheet, r: int, info: RosterDataInfo) -> dict[str, Any]:
    def val(fld: str) -> Any:
        c = info.columns.get(fld)
        return ws.cell(r, c).value if c else None

    def txt(v: Any) -> str:
        if v is None:
            return ""
        if isinstance(v, datetime):
            return v.strftime("%d/%m/%Y")
        if isinstance(v, date):
            return v.strftime("%d/%m/%Y")
        if isinstance(v, time):
            return v.strftime("%H:%M")
        return clean_text(v)

    snap = {
        "row": r,
        "from_date": txt(val("from_date")),
        "to_date": txt(val("to_date")),
        "login_time": txt(val("login_time")),
        "logout_time": txt(val("logout_time")),
        "login_noshow": txt(val("login_noshow")),
        "logout_noshow": txt(val("logout_noshow")),
        "next_day_logout": txt(val("next_day_logout")),
        "weekly_off": [x for x in (txt(val(f"weekly_off{i}")) for i in (1, 2, 3)) if x],
        "hidden": bool(ws.row_dimensions[r].hidden) if r in ws.row_dimensions else False,
    }
    watched = ("from_date", "to_date", "login_time", "logout_time", "login_noshow", "logout_noshow",
               "next_day_logout", "weekly_off1", "weekly_off2", "weekly_off3")
    snap["has_data"] = any(txt(val(f)) for f in watched)
    snap["formula_cells"] = [f for f in watched if isinstance(val(f), str) and str(val(f)).startswith("=")]
    return snap
