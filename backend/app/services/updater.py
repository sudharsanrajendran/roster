"""Applies an approved plan to the ORIGINAL RosterData workbook (specification sections 8, 19, 20).

Hard rules enforced here:

* the uploaded workbook is loaded with OpenPyXL, modified in place and saved under a NEW name - it is
  never recreated from scratch and the upload is never overwritten;
* only the approved cells are written; every cell keeps its own font / fill / border / alignment /
  number-format / protection (only ``cell.value`` is assigned);
* cells in blank rows that must be created (row insertion for shift changes) receive the style of the
  employee's existing row;
* **Login No Show** and **Logout No Show** are always cleared (genuinely empty);
* **NextDayLogout** is ``Y`` only for 3S, otherwise empty (never ``N``);
* nothing is ever deleted.
"""
from __future__ import annotations

import re
import shutil
import zipfile
from copy import copy
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from openpyxl import load_workbook
from openpyxl.formatting.formatting import ConditionalFormattingList
from openpyxl.formula.translate import Translator
from openpyxl.utils import get_column_letter, range_boundaries
from openpyxl.worksheet.dimensions import RowDimension
from openpyxl.worksheet.worksheet import Worksheet

from ..config import AppError, settings
from .planner import _allowed_name
from .rosterdata_inspector import RosterDataInfo

MAX_ROW = 1_048_576
WRITTEN_FIELDS = ["from_date", "to_date", "login_time", "logout_time", "login_noshow", "logout_noshow",
                  "next_day_logout", "weekly_off1", "weekly_off2", "weekly_off3"]


# ---------------------------------------------------------------------------------------------
# range transformation used identically by the updater and the validator
# ---------------------------------------------------------------------------------------------
def transform_range(ref: str, insertions_desc: list[tuple[int, int]]) -> str:
    """Excel semantics of inserting rows: ranges below shift, ranges spanning the point grow."""
    c1, r1, c2, r2 = range_boundaries(ref.replace("$", ""))
    for idx, n in insertions_desc:
        if r1 >= idx:
            r1, r2 = r1 + n, min(r2 + n, MAX_ROW)
        elif r2 >= idx:
            r2 = min(r2 + n, MAX_ROW)
    a, b = f"{get_column_letter(c1)}{r1}", f"{get_column_letter(c2)}{r2}"
    return a if a == b else f"{a}:{b}"


def transform_multi(sqref: str, insertions_desc: list[tuple[int, int]]) -> str:
    return " ".join(transform_range(p, insertions_desc) for p in str(sqref).split())


def insert_rows_safe(ws: Worksheet, idx: int, n: int) -> None:
    dims = {r: d for r, d in ws.row_dimensions.items() if r >= idx}
    ws.insert_rows(idx, n)
    for r in sorted(dims, reverse=True):
        d = dims[r]
        nd = RowDimension(ws, index=r + n, ht=d.ht, customHeight=d.customHeight, hidden=d.hidden,
                          outlineLevel=d.outlineLevel, collapsed=d.collapsed, thickBot=d.thickBot,
                          thickTop=d.thickTop)
        nd._style = copy(d._style)
        del ws.row_dimensions[r]
        ws.row_dimensions[r + n] = nd


def _adjust_sheet_ranges(ws: Worksheet, insertions_desc: list[tuple[int, int]]) -> None:
    for dv in ws.data_validations.dataValidation:
        dv.sqref = type(dv.sqref)(transform_multi(str(dv.sqref), insertions_desc))
    old = ws.conditional_formatting
    new = ConditionalFormattingList()
    for cf in old:
        rng = transform_multi(str(cf.sqref), insertions_desc)
        for rule in cf.rules:
            new.add(rng, rule)
    ws.conditional_formatting = new
    if ws.auto_filter and ws.auto_filter.ref:
        ws.auto_filter.ref = transform_range(ws.auto_filter.ref, insertions_desc)
    if ws.print_area:
        pa = ws.print_area
        ref = pa.split("!")[-1]
        ws.print_area = transform_multi(ref.replace(",", " "), insertions_desc).replace(" ", ",")


# ---------------------------------------------------------------------------------------------
# value formatting
# ---------------------------------------------------------------------------------------------
def _date_value(d: date, spec: dict[str, Any]) -> Any:
    if spec.get("mode") == "date":
        return datetime(d.year, d.month, d.day)
    return d.strftime(spec.get("format", "%d/%m/%Y"))


def _time_value(hhmm: str, spec: dict[str, Any]) -> Any:
    h, m = hhmm.split(":")
    t = time(int(h), int(m))
    if spec.get("mode") == "time":
        return t
    return t.strftime(spec.get("format", "%H:%M"))


@dataclass
class ApplyResult:
    sheet: str
    insertions: list[tuple[int, int]]                     # (original index, count), ascending
    written: dict[tuple[int, int], Any] = field(default_factory=dict)   # (new_row, col) -> value
    inserted_rows: dict[int, int] = field(default_factory=dict)         # new_row -> source new_row
    targets: list[dict[str, Any]] = field(default_factory=list)
    columns: dict[str, int] = field(default_factory=dict)
    writer: dict[str, Any] = field(default_factory=dict)
    comment_boxes_restored: bool = False

    def row_map(self, r: int) -> int:
        return r + sum(n for idx, n in self.insertions if idx <= r)

    @property
    def insertions_desc(self) -> list[tuple[int, int]]:
        return sorted(self.insertions, reverse=True)


def apply_updates(src: Path, dest: Path, info: RosterDataInfo, updates: list[dict[str, Any]]) -> ApplyResult:
    wb = load_workbook(src, keep_vba=False)
    ws: Worksheet = wb[info.sheet]
    cols = info.columns
    max_col = max(info.max_col, max(cols.values()))

    # ---- 1. row insertions (bottom-up so original indexes stay valid) ----------------------------------
    insertions: list[tuple[int, int]] = []
    for u in updates:
        extra = len(u["ranges"]) - len(u["existing_rows"])
        if extra > 0:
            insertions.append((max(u["existing_rows"]) + 1, extra))
    insertions.sort()
    result = ApplyResult(sheet=info.sheet, insertions=insertions, columns=dict(cols), writer=info.writer)
    desc = result.insertions_desc
    if desc:
        if info.insertion_blockers:
            raise AppError("Row insertion is not safe for this workbook: " + "; ".join(info.insertion_blockers),
                           409, code="insertion_blocked")
        for idx, n in desc:
            insert_rows_safe(ws, idx, n)
        _adjust_sheet_ranges(ws, desc)

    # ---- 2. write values -----------------------------------------------------------------------------
    weekday_lists = info.writer.get("weekday_lists", {})
    for u in updates:
        existing_new = [result.row_map(r) for r in u["existing_rows"]]
        extra = len(u["ranges"]) - len(existing_new)
        targets = list(existing_new)
        if extra > 0:
            ins_idx = max(u["existing_rows"]) + 1
            start = ins_idx + sum(n for i, n in insertions if i < ins_idx)
            src_row = existing_new[-1]
            for k in range(extra):
                rr = start + k
                _clone_row(ws, src_row, rr, max_col, set(cols[f] for f in WRITTEN_FIELDS if f in cols))
                result.inserted_rows[rr] = src_row
                targets.append(rr)
        for rng, row in zip(u["ranges"], targets):
            _write_range(ws, row, rng, info, weekday_lists, result)
        result.targets.append({"roster_key": u["roster_key"], "employee_key": u["employee_key"],
                               "employee_name": u["employee_name"], "rows": targets, "ranges": u["ranges"]})

    dest.parent.mkdir(parents=True, exist_ok=True)
    wb.save(dest)
    result.comment_boxes_restored = restore_comment_boxes(src, dest, info.sheet, insertions)
    return result


# ---------------------------------------------------------------------------------------------
# OpenPyXL re-draws cell-comment hover boxes at its default size. The original layout part
# (legacy VML drawing) is therefore copied back verbatim when every comment sits above the first
# inserted row, i.e. when the original anchors are still valid.
# ---------------------------------------------------------------------------------------------
def _sheet_vml(zf: zipfile.ZipFile, sheet: str) -> str | None:
    from lxml import etree
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
          "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
    wbx = etree.fromstring(zf.read("xl/workbook.xml"))
    rels = {r.get("Id"): r.get("Target") for r in etree.fromstring(zf.read("xl/_rels/workbook.xml.rels"))}
    part = None
    for sh in wbx.find("m:sheets", ns):
        if sh.get("name") == sheet:
            t = rels[sh.get("{%s}id" % ns["r"])]
            part = t.lstrip("/") if t.startswith("/") else "xl/" + t
    if not part:
        return None
    rel_name = part.replace("worksheets/", "worksheets/_rels/") + ".rels"
    if rel_name not in zf.namelist():
        return None
    for r in etree.fromstring(zf.read(rel_name)):
        if r.get("Type", "").endswith("/vmlDrawing"):
            t = r.get("Target")
            return t.lstrip("/") if t.startswith("/") else str(PurePosixPath(part).parent / t).replace("worksheets/../", "")
    return None


def vml_notes(data: bytes) -> list[tuple[str, str, str]]:
    """(row, column, anchor) of every note in a legacy VML drawing."""
    text = data.decode("utf-8", "ignore")
    out = []
    for block in re.findall(r"<(?:\w+:)?ClientData.*?</(?:\w+:)?ClientData>", text, flags=re.S):
        row = re.search(r"<(?:\w+:)?Row>(\d+)<", block)
        col = re.search(r"<(?:\w+:)?Column>(\d+)<", block)
        anc = re.search(r"<(?:\w+:)?Anchor>([^<]*)<", block)
        out.append((row.group(1) if row else "", col.group(1) if col else "", anc.group(1).strip() if anc else ""))
    return sorted(out)


def restore_comment_boxes(src: Path, dest: Path, sheet: str, insertions: list[tuple[int, int]]) -> bool:
    try:
        with zipfile.ZipFile(src) as zo, zipfile.ZipFile(dest) as zn:
            vo, vn = _sheet_vml(zo, sheet), _sheet_vml(zn, sheet)
            if not vo or not vn or vo not in zo.namelist() or vn not in zn.namelist():
                return False
            original = zo.read(vo)
            notes = vml_notes(original)
            first_insert = min((i for i, _ in insertions), default=10**9)
            if not notes or any(int(r) + 1 >= first_insert for r, _, _ in notes):
                return False
            if len(notes) != len(vml_notes(zn.read(vn))):
                return False
            tmp = dest.with_suffix(".tmp")
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as out:
                for info in zn.infolist():
                    out.writestr(info, original if info.filename == vn else zn.read(info.filename))
        shutil.move(tmp, dest)
        return True
    except (zipfile.BadZipFile, KeyError, ValueError, OSError):
        return False


def _clone_row(ws: Worksheet, src: int, dst: int, max_col: int, written_cols: set[int]) -> None:
    for c in range(1, max_col + 1):
        s, d = ws.cell(src, c), ws.cell(dst, c)
        d._style = copy(s._style)
        if c in written_cols:
            continue
        v = s.value
        if isinstance(v, str) and v.startswith("="):
            v = Translator(v, origin=s.coordinate).translate_formula(d.coordinate)
        d.value = v
    sd = ws.row_dimensions.get(src) if src in ws.row_dimensions else None
    if sd is not None and (sd.ht is not None or sd.hidden):
        nd = RowDimension(ws, index=dst, ht=sd.ht, customHeight=sd.customHeight, hidden=sd.hidden,
                          outlineLevel=sd.outlineLevel)
        nd._style = copy(sd._style)
        ws.row_dimensions[dst] = nd


def _set(ws: Worksheet, row: int, col: int, value: Any, result: ApplyResult) -> None:
    cell = ws.cell(row, col)
    if type(cell).__name__ == "MergedCell":
        raise AppError(f"Cell {cell.coordinate} is part of a merged range and cannot be written", 409)
    cell.value = value          # only the value is touched - style is retained as is
    result.written[(row, col)] = value


def _write_range(ws: Worksheet, row: int, rng: dict[str, Any], info: RosterDataInfo,
                 weekday_lists: dict[str, Any], result: ApplyResult) -> None:
    cols, w = info.columns, info.writer
    d0, d1 = date.fromisoformat(rng["start"]), date.fromisoformat(rng["end"])
    _set(ws, row, cols["from_date"], _date_value(d0, w.get("from_date", {})), result)
    _set(ws, row, cols["to_date"], _date_value(d1, w.get("to_date", {})), result)
    if "login_time" in cols:
        _set(ws, row, cols["login_time"], _time_value(rng["login"], w.get("login_time", {})), result)
    if "logout_time" in cols:
        _set(ws, row, cols["logout_time"], _time_value(rng["logout"], w.get("logout_time", {})), result)
    # Section 20 business rules
    for fld in ("login_noshow", "logout_noshow"):
        if fld in cols:
            _set(ws, row, cols[fld], None, result)               # genuinely empty
    if "next_day_logout" in cols:
        _set(ws, row, cols["next_day_logout"],
             settings.next_day_logout_value if rng["next_day_logout"] else None, result)
    for i in (1, 2, 3):
        fld = f"weekly_off{i}"
        if fld not in cols:
            continue
        day = rng["weekly_off"][i - 1] if i - 1 < len(rng["weekly_off"]) else None
        _set(ws, row, cols[fld], _allowed_name(day, weekday_lists.get(fld)) if day else None, result)
