"""Dynamic analysis of the NOC Shift Roster workbook.

Nothing here assumes sheet names, row numbers or column positions. For every worksheet the parser
locates:

* the **date header row** - the longest run of consecutive day numbers (1..31, wrapping at month end)
  or real dates;
* the optional **weekday row** (MON/TUE/...), used to cross-check the calendar;
* the **month / year** - from real dates, a title cell such as "January 2027", the sheet name, or the
  weekday row;
* the **employee name column** - the column left of the dates holding the names;
* the **employee rows** - every row below the header that has a name and roster codes.

If anything cannot be identified confidently the sheet is flagged ``needs_mapping`` and the user is
asked to confirm / enter the mapping in the UI (``overrides`` below) instead of the app guessing.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
from openpyxl import load_workbook

from ..utils.normalize import clean_text, norm_header

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_MONTH_RE = re.compile(
    r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|"
    r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b(?:[\s,.\-/']*(\d{4}|\d{2}))?",
    re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(20\d{2})\b")
_SKIP_NAMES = {"legend", "total", "totals", "total employees", "note", "notes", "grand total", "count"}
MIN_DATE_RUN = 5

# Header words that identify (or rule out) the employee-name column. Generic - no company/team names.
_NAME_HINTS = ("name", "employee", "associate", "resource", "staff", "engineer", "member", "agent",
               "analyst", "person", "consultant", "technician", "executive")
_NOT_NAME_HINTS = ("team", "department", "dept", "location", "project", "process", "account", "site", "lob",
                   "designation", "role", "manager", "lead", "supervisor", "group", "tower", "domain", "client",
                   "region", "city", "band", "grade", "skill", "phone", "mobile", "contact", "email", "mail",
                   "shift", "remarks", "comment", "status", "vertical", "function", "unit", "company", "branch")
_ID_HINTS = ("id", "empid", "employeeid", "empno", "employeeno", "employeenumber", "empcode", "employeecode",
             "associateid", "staffid", "resourceid", "psno", "ps", "badge", "code", "number", "no")
_PHONE_RE = re.compile(r"^\+?\d[\d\s\-]{9,}$")           # 10+ digits: phone numbers are never read as ids
_ID_VALUE_RE = re.compile(r"^[A-Za-z]{0,4}\d{3,9}[A-Za-z]{0,2}$")
_TIME_TXT = r"(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?"
_LEGEND_RE = re.compile(
    r"(?:\(\s*(?P<code1>[A-Za-z0-9/]{1,8})\s*\)|^\s*(?P<code2>[A-Za-z0-9/]{1,8})\s*(?:[-:=–]|\s{2,}))"
    r".*?" + _TIME_TXT + r"\s*(?:to|till|until|-|–|—)\s*" + _TIME_TXT, re.IGNORECASE)


@dataclass
class SheetParse:
    sheet: str
    state: str = "visible"
    detected: bool = False
    needs_mapping: bool = False
    confidence: float = 0.0
    mapping: dict[str, Any] = field(default_factory=dict)
    dates: list[date] = field(default_factory=list)
    employees: list[dict[str, Any]] = field(default_factory=list)  # {name,row,codes:[...]} (1-based row)
    codes_found: dict[str, int] = field(default_factory=dict)
    issues: list[dict[str, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    include: bool = True
    legend: dict[str, dict[str, str]] = field(default_factory=dict)   # shift timings written in the sheet
    name_header: str = ""
    period_source: str = ""

    def issue(self, level: str, message: str) -> None:
        self.issues.append({"level": level, "message": message})

    def to_api(self, include_codes: bool = False) -> dict[str, Any]:
        emps = []
        for e in self.employees:
            item = {"name": e["name"], "row": e["row"]}
            if include_codes:
                item["codes"] = e["codes"]
            emps.append(item)
        return {
            "sheet": self.sheet,
            "state": self.state,
            "detected": self.detected,
            "needs_mapping": self.needs_mapping,
            "include": self.include,
            "confidence": round(self.confidence, 2),
            "mapping": self.mapping,
            "period": ({"start": self.dates[0].isoformat(), "end": self.dates[-1].isoformat()}
                       if self.dates else None),
            "date_count": len(self.dates),
            "employee_count": len(self.employees),
            "employees": emps,
            "codes_found": self.codes_found,
            "issues": self.issues,
            "notes": self.notes,
            "name_header": self.name_header,
            "period_source": self.period_source,
            "legend": {k: {"login": v["login"], "logout": v["logout"]} for k, v in self.legend.items()},
        }


# ---------------------------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------------------------
def _is_blank(v: Any) -> bool:
    return v is None or (isinstance(v, float) and v != v) or (isinstance(v, str) and not v.strip())


def _as_day(v: Any) -> int | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)) and float(v).is_integer() and 1 <= int(v) <= 31:
        return int(v)
    if isinstance(v, str) and v.strip().isdigit() and 1 <= int(v.strip()) <= 31:
        return int(v.strip())
    return None


def _as_date(v: Any) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, pd.Timestamp):
        return v.to_pydatetime().date()
    if isinstance(v, date):
        return v
    return None


def _weekday_of(v: Any) -> int | None:
    if not isinstance(v, str):
        return None
    t = v.strip().lower()[:3]
    return WEEKDAYS.index(t) if t in WEEKDAYS else None


def _longest_run(row: list[Any]) -> tuple[int, int, str]:
    """Return (start_col, length, kind) of the longest run of consecutive day numbers / dates."""
    best = (0, 0, "")
    n = len(row)
    c = 0
    while c < n:
        d0, dt0 = _as_day(row[c]), _as_date(row[c])
        if d0 is None and dt0 is None:
            c += 1
            continue
        kind = "date" if dt0 is not None else "day"
        start, length = c, 1
        prev_d, prev_dt = d0, dt0
        c += 1
        while c < n:
            if kind == "day":
                cur = _as_day(row[c])
                if cur is not None and (cur == prev_d + 1 or (prev_d >= 28 and cur == 1)):
                    prev_d = cur
                    length += 1
                    c += 1
                    continue
            else:
                cur_dt = _as_date(row[c])
                if cur_dt is not None and cur_dt == prev_dt + timedelta(days=1):
                    prev_dt = cur_dt
                    length += 1
                    c += 1
                    continue
            break
        if length > best[1]:
            best = (start, length, kind)
    return best


def _month_year_in(text: str) -> tuple[int | None, int | None]:
    """Month / year mentioned in one piece of text ("January 2027", "JAN : 2027", "Jan-27", "01/2027")."""
    m = _MONTH_RE.search(text)
    if m:
        month = MONTHS[m.group(1)[:3].lower()]
        year = None
        yr = m.group(2)
        if yr:
            if len(yr) == 4:
                year = int(yr)
            elif re.search(r"[-/']\s*" + yr + r"\b", text):
                year = 2000 + int(yr)
        if year is None:
            ym = _YEAR_RE.search(text)
            if ym:
                year = int(ym.group(1))
        return month, year
    num = re.search(r"\b(\d{1,2})[/\-](20\d{2})\b", text)
    if num and 1 <= int(num.group(1)) <= 12:
        return int(num.group(1)), int(num.group(2))
    return None, None


def _find_month_year(grid: list[list[Any]], upto_row: int, sheet_name: str,
                     workbook_hints: list[tuple[str, str]] | None = None
                     ) -> tuple[int | None, int | None, str, list[str]]:
    """Month / year from (in order) the sheet's title block, the sheet name, the workbook title and the
    file name. Returns (month, year, source, conflicts); conflicts lists disagreeing sources so that the
    user is asked to confirm instead of the parser silently picking one."""
    month = year = None
    source = ""
    conflicts: list[str] = []
    texts: list[tuple[str, str]] = []
    for r in range(0, min(upto_row + 1, len(grid))):
        for v in grid[r]:
            if isinstance(v, str) and v.strip():
                texts.append((v, f"title text '{clean_text(v)[:60]}'"))
    for text, label in texts:
        mm, yy = _month_year_in(text)
        if mm:
            month, year, source = mm, yy, label
            break
    sm, sy = _month_year_in(sheet_name)
    if month is None and sm:
        month, year, source = sm, sy, f"sheet name '{sheet_name}'"
    elif month and sm and sm != month:
        conflicts.append(f"{source} says {calendar.month_name[month]} but the sheet name '{sheet_name}' says "
                         f"{calendar.month_name[sm]}")
    elif month and sm == month and sy and year and sy != year:
        conflicts.append(f"{source} says {year} but the sheet name '{sheet_name}' says {sy}")
    if month is None:
        for text, label in workbook_hints or []:
            mm, yy = _month_year_in(text)
            if mm:
                month, year, source = mm, yy, label
                break
    if month is not None and year is None:
        # a year anywhere in the title block (e.g. "FY 2027"), then in the sheet name / workbook hints
        for text, _ in texts + [(sheet_name, "")] + list(workbook_hints or []):
            ym = _YEAR_RE.search(text)
            if ym:
                year = int(ym.group(1))
                break
    return month, year, source, conflicts


def _parse_time(h: str | None, m: str | None, ampm: str | None) -> str | None:
    if h is None:
        return None
    hour, minute = int(h), int(m or 0)
    ap = (ampm or "").replace(".", "").lower()
    if ap == "pm" and hour < 12:
        hour += 12
    elif ap == "am" and hour == 12:
        hour = 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return f"{hour:02d}:{minute:02d}"


def find_shift_legend(grid: list[list[Any]]) -> dict[str, dict[str, str]]:
    """Shift timings written in the roster itself, e.g. "First Shift(1S) 06:30 AM to 03:30 PM (IST)" or
    "N - 22:00 to 07:00". Returns {CODE: {"login", "logout", "text"}}; nothing is guessed."""
    found: dict[str, dict[str, str]] = {}
    for row in grid:
        for v in row:
            if not isinstance(v, str) or len(v) > 160 or not re.search(r"\d", v):
                continue
            m = _LEGEND_RE.search(v)
            if not m:
                continue
            code = (m.group("code1") or m.group("code2") or "").strip().upper()
            g = m.groups()
            login, logout = _parse_time(g[2], g[3], g[4]), _parse_time(g[5], g[6], g[7])
            if not code or not login or not logout or login == logout or code.isdigit():
                continue
            found.setdefault(code, {"login": login, "logout": logout, "text": clean_text(v)[:120]})
    return found


def _header_text(grid: list[list[Any]], col: int, header_idx: int) -> str:
    """Closest non-empty text at or above the date header row in this column."""
    for r in range(header_idx, max(-1, header_idx - 4), -1):
        v = grid[r][col] if col < len(grid[r]) else None
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def _header_kind(text: str) -> str:
    """name | id | other | unknown, from a column heading."""
    low = text.lower()
    tokens = re.findall(r"[a-z]+", low)
    if not tokens:
        return "unknown"
    if any(t in ("id", "no", "code", "number", "num", "nos") for t in tokens) or norm_header(text) in _ID_HINTS:
        return "id" if not any(t.startswith(p) for t in tokens for p in ("phone", "mobile", "contact")) else "other"
    pos = any(t.startswith(h) for t in tokens for h in _NAME_HINTS)
    neg = any(t.startswith(h) for t in tokens for h in _NOT_NAME_HINTS)
    if pos and neg:
        boss = any(t.startswith(x) for t in tokens for x in ("manager", "lead", "supervisor"))
        return "name" if not boss and ("member" in tokens or tokens[-1] in ("name", "member")) else "other"
    if pos:
        return "name"
    if neg:
        return "other"
    return "unknown"


def _is_count_row(codes: list[Any]) -> bool:
    """A summary / legend row: every filled day cell is a number (head counts, totals)."""
    filled = [c for c in codes if not _is_blank(c)]
    return bool(filled) and all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in filled)


def _person_like(value: str) -> bool:
    words = value.split()
    return (bool(re.search(r"[A-Za-z]{2,}", value)) and not re.search(r"\d", value)
            and 1 <= len(words) <= 6 and len(value) <= 60)


def _id_value(v: Any) -> str | None:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).strip()
    if not s or _PHONE_RE.match(s) or not _ID_VALUE_RE.match(s):
        return None
    return s


def _assign_dates(days: list[int], month: int, year: int) -> list[date]:
    out: list[date] = []
    prev = None
    y, m = year, month
    for d in days:
        if prev is not None and d < prev:
            m += 1
            if m > 12:
                m, y = 1, y + 1
        out.append(date(y, m, d))  # ValueError for e.g. 31 Feb is handled by caller
        prev = d
    return out


# ---------------------------------------------------------------------------------------------
# sheet parser
# ---------------------------------------------------------------------------------------------
def parse_sheet(grid: list[list[Any]], sheet: str, overrides: dict[str, Any] | None = None,
                hint_year: int | None = None, state: str = "visible",
                workbook_hints: list[tuple[str, str]] | None = None) -> SheetParse:
    ov = {k: v for k, v in (overrides or {}).items() if v not in (None, "")}
    res = SheetParse(sheet=sheet, state=state)
    res.legend = find_shift_legend(grid) if grid else {}
    res.include = bool(ov.get("include", state == "visible"))
    if not grid or not any(not _is_blank(v) for row in grid for v in row):
        res.issue("info", "Sheet is empty")
        return res

    # -- 1. date header row ------------------------------------------------------------------
    header_idx = start_col = run_len = None
    kind = ""
    if ov.get("header_row"):
        header_idx = int(ov["header_row"]) - 1
        if header_idx >= len(grid):
            res.issue("error", f"Header row {ov['header_row']} is outside the sheet")
            res.needs_mapping = True
            return res
        s, ln, kind = _longest_run(grid[header_idx])
        start_col = (int(ov["first_date_col"]) - 1) if ov.get("first_date_col") else s
        if ov.get("last_date_col"):
            run_len = int(ov["last_date_col"]) - start_col
        else:
            run_len = ln if s == start_col else 0
            if not run_len:
                _, ln2, _ = _longest_run(grid[header_idx][start_col:])
                run_len = ln2
        if not kind:
            kind = "date" if _as_date(grid[header_idx][start_col]) else "day"
    else:
        best_len = 0
        for r in range(0, min(len(grid), 60)):
            s, ln, k = _longest_run(grid[r])
            if ln > best_len:
                best_len, header_idx, start_col, kind = ln, r, s, k
        run_len = best_len
        if best_len < MIN_DATE_RUN:
            res.issue("error", "No row of consecutive dates (day numbers 1..31 or real dates) was found")
            res.needs_mapping = True
            res.notes.append("Not recognised as a roster sheet")
            return res
    if ov.get("first_date_col") and not ov.get("header_row") and header_idx is not None:
        start_col = int(ov["first_date_col"]) - 1
    if ov.get("last_date_col"):
        run_len = int(ov["last_date_col"]) - start_col
    if run_len is None or run_len < 1:
        res.issue("error", "Date column range is invalid")
        res.needs_mapping = True
        return res
    end_col = start_col + run_len - 1
    header = grid[header_idx]
    confidence = 0.55 + min(run_len, 31) / 31 * 0.2  # base on run length
    if ov.get("header_row"):
        confidence = max(confidence, 0.95)

    # -- 2. month / year / dates ---------------------------------------------------------------
    raw_cells = header[start_col:end_col + 1]
    month = year = None
    src = ""
    dates: list[date] = []
    if kind == "date" and all(_as_date(v) for v in raw_cells):
        dates = [_as_date(v) for v in raw_cells]  # type: ignore[misc]
        src = "dates in the header row"
        confidence += 0.15
        t_m, t_y, t_src, _ = _find_month_year(grid, header_idx, sheet, None)
        months_in_dates = {(d.year, d.month) for d in dates}
        if t_m and not ov.get("header_row") and len(months_in_dates) == 1:
            (dy, dm), = months_in_dates
            if t_m != dm or (t_y and t_y != dy):
                res.issue("error", f"The {t_src} says {calendar.month_name[t_m]} {t_y or ''} but the date header "
                                   f"holds {calendar.month_name[dm]} {dy}. Please confirm the month / year.".replace("  ", " "))
                res.needs_mapping = True
                confidence -= 0.3
    else:
        days = [_as_day(v) for v in raw_cells]
        if None in days:
            res.issue("error", "Date header contains non-day values inside the selected column range")
            res.needs_mapping = True
            res.mapping = {"header_row": header_idx + 1, "first_date_col": start_col + 1,
                           "last_date_col": end_col + 1}
            return res
        month = ov.get("month") and int(ov["month"])
        year = ov.get("year") and int(ov["year"])
        auto_m, auto_y, src, conflicts = _find_month_year(grid, header_idx, sheet, workbook_hints)
        if ov.get("month") or ov.get("year"):
            src = "mapping entered by the user"
        elif conflicts:
            for c in conflicts:
                res.issue("error", f"Conflicting month/year: {c}. Please confirm the month / year.")
            res.needs_mapping = True
            res.mapping = {"header_row": header_idx + 1, "first_date_col": start_col + 1,
                           "last_date_col": end_col + 1, "month": auto_m, "year": auto_y}
            return res
        month = month or auto_m
        year = year or auto_y
        # weekday row, used to infer a missing year and to cross-check
        wk_idx = None
        for cand in (header_idx - 1, header_idx + 1):
            if 0 <= cand < len(grid):
                wks = [_weekday_of(v) for v in grid[cand][start_col:end_col + 1]]
                if sum(w is not None for w in wks) >= max(3, int(0.6 * run_len)):
                    wk_idx = cand
                    break
        if month and not year and hint_year:
            year = hint_year
            src += f" + year {hint_year} taken from another sheet"
        if month and not year and wk_idx is not None:
            first_wd = _weekday_of(grid[wk_idx][start_col])
            cands = [y for y in range(date.today().year - 3, date.today().year + 4)
                     if first_wd is not None and date(y, month, days[0]).weekday() == first_wd]
            if len(cands) == 1:
                year = cands[0]
                src += f"; year {year} inferred from the weekday row"
                confidence -= 0.1
        if not month or not year:
            res.issue("error", "Month / year of the roster could not be determined. Please enter them.")
            res.needs_mapping = True
            res.mapping = {"header_row": header_idx + 1, "first_date_col": start_col + 1,
                           "last_date_col": end_col + 1, "month": month, "year": year}
            return res
        try:
            dates = _assign_dates([int(d) for d in days if d is not None], month, year)
        except ValueError:
            res.issue("error", f"Day numbers are not valid for {calendar.month_name[month]} {year}")
            res.needs_mapping = True
            res.mapping = {"header_row": header_idx + 1, "first_date_col": start_col + 1,
                           "last_date_col": end_col + 1, "month": month, "year": year}
            return res
        confidence += 0.1 if "mapping entered" not in src else 0.0

    # -- 3. weekday cross-check ----------------------------------------------------------------
    weekday_row = None
    for cand in (header_idx - 1, header_idx + 1):
        if 0 <= cand < len(grid):
            wks = [_weekday_of(v) for v in grid[cand][start_col:end_col + 1]]
            if sum(w is not None for w in wks) >= max(3, int(0.6 * run_len)):
                weekday_row = cand
                bad = [d for d, w in zip(dates, wks) if w is not None and d.weekday() != w]
                if bad:
                    res.issue("error", f"Weekday labels in row {cand + 1} do not match the calendar for "
                                       f"{dates[0]:%B %Y} ({len(bad)} mismatch(es), first at {bad[0]:%d/%m/%Y}). "
                                       "Check the month / year.")
                    res.needs_mapping = True
                    confidence -= 0.3
                else:
                    confidence += 0.1
                break

    # -- 4. employee name column -----------------------------------------------------------------
    # Rows that carry roster codes (summary / legend rows holding only numbers are not employees).
    data_rows = [r for r in range(header_idx + 1, len(grid))
                 if any(not _is_blank(x) for x in grid[r][start_col:end_col + 1])
                 and not _is_count_row(grid[r][start_col:end_col + 1])]
    name_col = int(ov["name_col"]) - 1 if ov.get("name_col") else None
    name_header = ""
    if name_col is None:
        # Score every column left of the dates. A name column is filled on (almost) every roster row, holds
        # person-like text and is (almost) unique per row; a team / department column repeats a handful of
        # values, so its distinct ratio is low. The heading, when there is one, confirms or rules it out.
        scores: list[tuple[float, int, str]] = []
        for c in range(0, start_col):
            vals = [clean_text(grid[r][c]) for r in data_rows
                    if c < len(grid[r]) and isinstance(grid[r][c], str) and grid[r][c].strip()]
            if not vals or not data_rows:
                continue
            coverage = len(vals) / len(data_rows)
            distinct = len({v.lower() for v in vals}) / len(vals)
            person = sum(1 for v in vals if _person_like(v)) / len(vals)
            hdr = _header_text(grid, c, header_idx)
            kind = _header_kind(hdr)
            score = coverage * person * (0.3 + 0.7 * distinct)
            score += {"name": 0.5, "other": -0.6, "id": -0.8}.get(kind, 0.0)
            if len(vals) == 1:
                score -= 0.2  # one row tells little about the column
            scores.append((score, c, kind))
        scores.sort(reverse=True)
        if not scores or scores[0][0] < 0.35:
            res.issue("error", "Employee name column could not be identified")
            res.needs_mapping = True
            res.mapping = {"header_row": header_idx + 1, "first_date_col": start_col + 1,
                           "last_date_col": end_col + 1, "month": dates[0].month, "year": dates[0].year}
            return res
        name_col = scores[0][1]
        if len(scores) > 1 and scores[1][0] > 0.85 * scores[0][0] and scores[0][2] != "name":
            res.issue("warning", "More than one column looks like an employee name column; please confirm "
                                 f"column {_col_letter(name_col + 1)}")
            confidence -= 0.2
        elif scores[0][2] == "name":
            confidence += 0.05
    else:
        confidence = max(confidence, 0.9)
    name_header = _header_text(grid, name_col, header_idx)

    # -- 4b. optional employee-id column (used only for exact matching against RosterData ids) -------
    id_col = int(ov["id_col"]) - 1 if ov.get("id_col") else None
    if id_col is None and data_rows:
        best: tuple[float, int] | None = None
        for c in range(0, start_col):
            if c == name_col:
                continue
            raw = [grid[r][c] if c < len(grid[r]) else None for r in data_rows]
            filled = [v for v in raw if not _is_blank(v)]
            if not filled:
                continue
            ids = [_id_value(v) for v in filled]
            valid = [i for i in ids if i]
            kind = _header_kind(_header_text(grid, c, header_idx))
            if kind == "other" or len(valid) < 0.8 * len(filled) or len(filled) < 0.6 * len(data_rows):
                continue
            if len(set(valid)) < 0.95 * len(valid):
                continue
            s = len(valid) / len(data_rows) + (0.5 if kind == "id" else 0.0)
            if best is None or s > best[0]:
                best = (s, c)
        id_col = best[1] if best else None

    # -- 5. employees -----------------------------------------------------------------------------
    codes_found: dict[str, int] = {}
    employees: list[dict[str, Any]] = []
    for r in range(header_idx + 1, len(grid)):
        row = grid[r]
        name = clean_text(row[name_col]) if name_col < len(row) else ""
        day_cells = row[start_col:end_col + 1]
        codes = [None if _is_blank(v) else clean_text(v).upper() for v in day_cells]
        filled = [c for c in codes if c]
        if _is_count_row(day_cells):
            continue  # head-count / legend / total rows
        if not name:
            if filled:
                res.issue("warning", f"Row {r + 1} has roster codes but no employee name; it was ignored")
            continue
        if name.lower() in _SKIP_NAMES or not filled:
            continue
        if isinstance(row[name_col], (int, float)):
            continue
        emp_id = _id_value(row[id_col]) if id_col is not None and id_col < len(row) else None
        employees.append({"name": name, "row": r + 1, "codes": codes, "emp_id": emp_id})
        for c in filled:
            codes_found[c] = codes_found.get(c, 0) + 1
    if not employees:
        res.issue("error", "No employee rows with roster codes were found below the date header")
        res.needs_mapping = True
        confidence = min(confidence, 0.4)

    res.detected = bool(employees)
    res.confidence = max(0.0, min(confidence, 1.0))
    res.dates = dates
    res.employees = employees
    res.codes_found = dict(sorted(codes_found.items()))
    res.mapping = {
        "header_row": header_idx + 1,
        "weekday_row": (weekday_row + 1) if weekday_row is not None else None,
        "name_col": name_col + 1,
        "id_col": (id_col + 1) if id_col is not None else None,
        "first_date_col": start_col + 1,
        "last_date_col": end_col + 1,
        "month": dates[0].month,
        "year": dates[0].year,
    }
    res.name_header = name_header
    res.period_source = src
    res.notes.append(f"Period from {src}")
    if res.confidence < 0.7 and not res.needs_mapping:
        res.needs_mapping = True
        res.issue("warning", "Layout detected with low confidence; please confirm the column mapping")
    if len(set(dates)) != len(dates):
        res.issue("error", "Duplicate dates in the header row")
        res.needs_mapping = True
    return res


def _col_letter(idx: int) -> str:
    s = ""
    while idx:
        idx, rem = divmod(idx - 1, 26)
        s = chr(65 + rem) + s
    return s


# ---------------------------------------------------------------------------------------------
# workbook parser
# ---------------------------------------------------------------------------------------------
def load_grids(path: Path) -> list[tuple[str, str, list[list[Any]]]]:
    """Read every worksheet into a grid of Python values (formulas -> cached values)."""
    wb = load_workbook(path, read_only=True, data_only=True, keep_vba=False)
    states = {ws.title: ws.sheet_state for ws in wb.worksheets}
    names = list(wb.sheetnames)
    wb.close()
    frames = pd.read_excel(path, sheet_name=None, header=None, dtype=object, engine="openpyxl")
    out: list[tuple[str, str, list[list[Any]]]] = []
    for name in names:
        df = frames.get(name)
        if df is None:
            continue
        df = df.astype(object).where(df.notna(), None)
        out.append((name, states.get(name, "visible"), df.values.tolist()))
    return out


def _workbook_hints(path: Path, filename: str | None) -> list[tuple[str, str]]:
    """Workbook-level month/year sources, used only when a sheet itself names no month."""
    hints: list[tuple[str, str]] = []
    try:
        wb = load_workbook(path, read_only=True)
        title = (wb.properties.title or "").strip()
        wb.close()
        if title:
            hints.append((title, f"workbook title '{clean_text(title)[:60]}'"))
    except Exception:  # noqa: BLE001 - metadata is optional
        pass
    if filename:
        stem = Path(filename).stem
        hints.append((stem.replace("_", " "), f"file name '{filename}'"))
    return hints


def parse_roster(path: Path, overrides: dict[str, dict[str, Any]] | None = None,
                 filename: str | None = None) -> list[SheetParse]:
    overrides = overrides or {}
    results: list[SheetParse] = []
    hint_year: int | None = None
    hints = _workbook_hints(path, filename)
    # first pass picks up a year from any sheet so month-only sheets (e.g. "Feb") can reuse it
    parsed_first: list[tuple[str, str, list[list[Any]]]] = load_grids(path)
    for name, state, grid in parsed_first:
        sp = parse_sheet(grid, name, overrides.get(name), hint_year, state, hints)
        if sp.dates and hint_year is None:
            hint_year = sp.dates[0].year
        results.append(sp)
    # second pass for sheets that failed only because the year was missing
    if hint_year:
        for i, sp in enumerate(results):
            if sp.needs_mapping and not sp.employees and sp.mapping.get("month") and not sp.mapping.get("year"):
                name, state, grid = parsed_first[i]
                results[i] = parse_sheet(grid, name, overrides.get(name), hint_year, state, hints)
    return results
