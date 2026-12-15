"""Final validation: original workbook  vs  generated workbook (specification sections 19 and 20).

Two independent comparisons are made, both mapped through the exact row shifts caused by approved row
insertions:

1. **OpenPyXL view** - cell values, fonts, fills, borders, alignment, number formats, protection,
   row heights, column widths, merged cells, data validations, conditional formats, print / page /
   header-footer settings, sheet order and visibility, comments, defined names ...
2. **Raw XML view** - every cell's value / type and its *resolved* style (font, fill, border, number
   format, alignment, protection read straight from ``styles.xml``), row and column attributes.
   This catches anything OpenPyXL's own object model would silently lose or normalise.

On top of that the business rules of section 20 are verified on every updated row and the roster is
reconstructed day-by-day from the generated rows and compared with the NOC roster.

The report is ``passed`` only when no check failed. The API refuses to serve a file whose
validation did not pass.
"""
from __future__ import annotations

import zipfile
from copy import copy
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path, PurePosixPath
from typing import Any

from lxml import etree
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.formula.translate import Translator

from ..config import settings
from .rosterdata_inspector import RosterDataInfo
from .shift_mapping import ShiftMap, norm_code
from .updater import ApplyResult, transform_multi, transform_range

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
MAX_DETAILS = 25


@dataclass
class Check:
    id: str
    title: str
    status: str = "pass"          # pass | fail | warn
    details: list[str] = field(default_factory=list)

    def fail(self, msg: str) -> None:
        self.status = "fail"
        self.details.append(msg)

    def warn(self, msg: str) -> None:
        if self.status == "pass":
            self.status = "warn"
        self.details.append(msg)

    def to_api(self) -> dict[str, Any]:
        extra = len(self.details) - MAX_DETAILS
        d = self.details[:MAX_DETAILS] + ([f"… and {extra} more"] if extra > 0 else [])
        return {"id": self.id, "title": self.title, "status": self.status, "details": d}


@dataclass
class ValidationReport:
    checks: list[Check] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return all(c.status != "fail" for c in self.checks)

    def add(self, check: Check) -> Check:
        self.checks.append(check)
        return check

    def to_api(self) -> dict[str, Any]:
        return {"passed": self.passed,
                "failed": sum(c.status == "fail" for c in self.checks),
                "warnings": sum(c.status == "warn" for c in self.checks),
                "checks": [c.to_api() for c in self.checks], "stats": self.stats}


# ===============================================================================================
# raw XML reader (independent of OpenPyXL's object model)
# ===============================================================================================
_BOOL_TAGS = {"b", "i", "strike", "condense", "extend", "outline", "shadow"}


def _local(tag: str) -> str:
    return tag.split("}")[-1]


def _norm_val(tag: str, key: str, val: str) -> str:
    if key == "rgb":
        return val.upper()[-6:]
    if val in ("true", "1") and (tag in _BOOL_TAGS or key in ("wrapText", "shrinkToFit", "locked", "hidden",
                                                             "justifyLastLine", "quotePrefix", "customWidth",
                                                             "customHeight", "collapsed", "bestFit")):
        return "1"
    if val in ("false", "0") and (tag in _BOOL_TAGS or key in ("wrapText", "shrinkToFit", "locked", "hidden",
                                                               "justifyLastLine", "quotePrefix", "customWidth",
                                                               "customHeight", "collapsed", "bestFit")):
        return "0"
    try:
        return repr(float(val))
    except ValueError:
        return val


def _canon(el: etree._Element) -> Any:
    tag = _local(el.tag)
    attrs = {}
    for k, v in el.attrib.items():
        k = _local(k)
        attrs[k] = _norm_val(tag, k, v)
    if tag in _BOOL_TAGS and attrs.get("val") is None:
        attrs["val"] = "1"
    if tag == "patternFill" and attrs.get("patternType", "none") == "none":
        return ("patternFill", (("patternType", "none"),), ())
    # an explicitly-false default attribute is the same as an absent one
    for k in [k for k, v in attrs.items() if v == "0" and k in ("hidden", "wrapText", "shrinkToFit", "quotePrefix")]:
        del attrs[k]
    kids = tuple(sorted((_canon(c) for c in el if isinstance(c.tag, str)), key=repr))
    kids = tuple(k for k in kids if k[1] or k[2])  # drop empty children such as <left/>
    return (tag, tuple(sorted(attrs.items())), kids)


class RawBook:
    def __init__(self, path: Path):
        self.zf = zipfile.ZipFile(path)
        self.sheet_parts = self._sheet_parts()
        self.sst = self._shared_strings()
        self._load_styles()
        self._cache: dict[str, Any] = {}

    def close(self) -> None:
        self.zf.close()

    def _xml(self, name: str) -> etree._Element:
        return etree.fromstring(self.zf.read(name))

    def _sheet_parts(self) -> dict[str, str]:
        wb = self._xml("xl/workbook.xml")
        rels = self._xml("xl/_rels/workbook.xml.rels")
        targets = {r.get("Id"): r.get("Target") for r in rels}
        out = {}
        for s in wb.find("m:sheets", NS):
            rid = s.get("{%s}id" % NS["r"])
            t = targets[rid]
            t = t.lstrip("/") if t.startswith("/") else str(PurePosixPath("xl") / t)
            out[s.get("name")] = t
        return out

    def _shared_strings(self) -> list[str]:
        if "xl/sharedStrings.xml" not in self.zf.namelist():
            return []
        root = self._xml("xl/sharedStrings.xml")
        return ["".join(si.itertext()) for si in root.findall("m:si", NS)]

    def _load_styles(self) -> None:
        root = self._xml("xl/styles.xml")
        self.numfmts = {int(n.get("numFmtId")): n.get("formatCode") for n in root.findall("m:numFmts/m:numFmt", NS)}
        self.fonts = [_canon(e) for e in root.findall("m:fonts/m:font", NS)]
        self.fills = [_canon(e) for e in root.findall("m:fills/m:fill", NS)]
        self.borders = [_canon(e) for e in root.findall("m:borders/m:border", NS)]
        self.xfs: list[Any] = []
        for xf in root.findall("m:cellXfs/m:xf", NS):
            nid = int(xf.get("numFmtId", "0"))
            fmt = self.numfmts.get(nid, f"builtin:{nid}")
            al = xf.find("m:alignment", NS)
            pr = xf.find("m:protection", NS)
            self.xfs.append((
                self.fonts[int(xf.get("fontId", "0"))] if self.fonts else None,
                self.fills[int(xf.get("fillId", "0"))] if self.fills else None,
                self.borders[int(xf.get("borderId", "0"))] if self.borders else None,
                fmt,
                _canon(al) if al is not None and (al.attrib or len(al)) else None,
                _canon(pr) if pr is not None and (pr.attrib or len(pr)) else None,
                _norm_val("xf", "quotePrefix", xf.get("quotePrefix", "0")),
            ))
        self.default_style = self.xfs[0] if self.xfs else None

    def style(self, s: str | None) -> Any:
        return self.xfs[int(s)] if s not in (None, "") and int(s) < len(self.xfs) else self.default_style

    def sheet(self, name: str) -> dict[str, Any]:
        if name in self._cache:
            return self._cache[name]
        root = self._xml(self.sheet_parts[name])
        cells: dict[tuple[int, int], Any] = {}
        rows: dict[int, Any] = {}
        for row in root.iterfind(".//m:sheetData/m:row", NS):
            r = int(row.get("r"))
            rows[r] = (
                _norm_val("row", "ht", row.get("ht", "")) if row.get("ht") else None,
                _norm_val("row", "customHeight", row.get("customHeight", "0")),
                _norm_val("row", "hidden", row.get("hidden", "0")),
                row.get("outlineLevel", "0"),
                _norm_val("row", "collapsed", row.get("collapsed", "0")),
                self.style(row.get("s")) if row.get("customFormat") in ("1", "true") else None,
            )
            for c in row.iterfind("m:c", NS):
                ref = c.get("r")
                col = 0
                for ch in ref:
                    if ch.isalpha():
                        col = col * 26 + ord(ch.upper()) - 64
                t = c.get("t")
                v = c.find("m:v", NS)
                f = c.find("m:f", NS)
                if t == "s" and v is not None:
                    val = ("s", self.sst[int(v.text)])
                elif t == "inlineStr":
                    val = ("s", "".join(c.find("m:is", NS).itertext()))
                elif v is not None and v.text is not None:
                    try:
                        val = ("n", repr(float(v.text))) if t in (None, "n") else (t, v.text)
                    except ValueError:
                        val = (t, v.text)
                else:
                    val = None
                formula = (f.text or "", tuple(sorted(f.attrib.items()))) if f is not None else None
                cells[(r, col)] = (val, formula, self.style(c.get("s")))
        cols: dict[int, Any] = {}
        for c in root.iterfind(".//m:cols/m:col", NS):
            attrs = (
                _norm_val("col", "width", c.get("width", "")) if c.get("width") else None,
                _norm_val("col", "customWidth", c.get("customWidth", "0")),
                _norm_val("col", "hidden", c.get("hidden", "0")),
                c.get("outlineLevel", "0"),
                _norm_val("col", "collapsed", c.get("collapsed", "0")),
                self.style(c.get("style")) if c.get("style") else None,
            )
            for i in range(int(c.get("min")), min(int(c.get("max")), 16384) + 1):
                cols[i] = attrs
        out = {"cells": cells, "rows": rows, "cols": cols}
        self._cache[name] = out
        return out


# ===============================================================================================
# helpers for the OpenPyXL-view comparison
# ===============================================================================================
def _style_attrs(cell) -> dict[str, Any]:
    return {"font": copy(cell.font), "fill": copy(cell.fill), "border": copy(cell.border),
            "alignment": copy(cell.alignment), "number_format": cell.number_format,
            "protection": copy(cell.protection)}


def _style_diff(a, b) -> list[str]:
    sa, sb = _style_attrs(a), _style_attrs(b)
    return [k for k in sa if sa[k] != sb[k]]


def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and v.strip() == "")


def _dv_sig(dv, insertions_desc) -> tuple:
    return (dv.type, dv.formula1, dv.formula2, dv.operator, bool(dv.allow_blank), bool(dv.showErrorMessage),
            bool(dv.showInputMessage), dv.errorTitle, dv.error, dv.promptTitle, dv.prompt, dv.errorStyle,
            bool(dv.showDropDown), dv.imeMode,
            tuple(sorted(transform_multi(str(dv.sqref), insertions_desc).split())))


def _cf_sig(cf, insertions_desc) -> list[tuple]:
    rng = tuple(sorted(transform_multi(str(cf.sqref), insertions_desc).split()))
    return [(rng, r.type, r.operator, tuple(r.formula or ()), r.priority, r.stopIfTrue,
             repr(r.dxf) if r.dxf is not None else None) for r in cf.rules]


def _col_eff(ws, idx: int) -> tuple:
    for d in ws.column_dimensions.values():
        lo, hi = (d.min or 0), (d.max or 0)
        if lo <= idx <= hi:
            return (d.width if d.customWidth or d.width else None, bool(d.hidden), d.outlineLevel or 0,
                    copy(d.font) if d.has_style else None)
    return (None, False, 0, None)


def _fmt(v: Any) -> str:
    return repr(v) if not isinstance(v, (datetime, date, time)) else v.isoformat()


# ===============================================================================================
# main entry point
# ===============================================================================================
def validate_workbooks(original: Path, updated: Path, info: RosterDataInfo, res: ApplyResult,
                       shift_map: ShiftMap, roster_employees: dict[str, dict[str, Any]],
                       approved_roster_keys: list[str]) -> ValidationReport:
    report = ValidationReport()
    wo = load_workbook(original, keep_vba=False)
    wn = load_workbook(updated, keep_vba=False)
    ins = res.insertions_desc
    sheet = res.sheet

    # ------------------------------------------------------------------------------------------------
    c = report.add(Check("structure", "Worksheet names, order and visibility are unchanged"))
    if wo.sheetnames != wn.sheetnames:
        c.fail(f"Worksheets differ: {wo.sheetnames} -> {wn.sheetnames}")
    else:
        for a, b in zip(wo.worksheets, wn.worksheets):
            if a.sheet_state != b.sheet_state:
                c.fail(f"Sheet '{a.title}' visibility changed ({a.sheet_state} -> {b.sheet_state})")
            if a.sheet_properties.tabColor != b.sheet_properties.tabColor:
                c.fail(f"Sheet '{a.title}' tab colour changed")
    if sheet not in wn.sheetnames:
        c.fail(f"The RosterData worksheet '{sheet}' is missing from the generated workbook")
        return report
    ws_o, ws_n = wo[sheet], wn[sheet]

    # ------------------------------------------------------------------------------------------------
    c = report.add(Check("titles", "Titles, headings and all unrelated cells are unchanged"))
    c_style = report.add(Check("styles", "Fonts, colours, borders, alignment, number formats and protection are preserved"))
    changed_cells = 0
    max_c = max(ws_o.max_column, ws_n.max_column)
    for r in range(1, ws_o.max_row + 1):
        nr = res.row_map(r)
        for col in range(1, max_c + 1):
            a, b = ws_o.cell(r, col), ws_n.cell(nr, col)
            expected_written = (nr, col) in res.written
            sd = _style_diff(a, b)
            if sd:
                c_style.fail(f"{a.coordinate}->{b.coordinate}: {', '.join(sd)} differ")
            if expected_written:
                if b.value != res.written[(nr, col)] and not (_blank(b.value) and _blank(res.written[(nr, col)])):
                    c.fail(f"{b.coordinate}: written value changed unexpectedly ({_fmt(b.value)})")
                continue
            va, vb = a.value, b.value
            if va != vb:
                c.fail(f"{a.coordinate}->{b.coordinate}: value changed {_fmt(va)} -> {_fmt(vb)}")
                changed_cells += 1
            ca, cb = a.comment, b.comment
            if (ca is None) != (cb is None) or (ca and cb and (ca.text != cb.text or ca.author != cb.author)):
                c.fail(f"{a.coordinate}: cell comment changed")
    # new rows
    inserted_expected = set(res.inserted_rows)
    for nr in range(1, ws_n.max_row + 1):
        if nr in inserted_expected:
            src = res.inserted_rows[nr]
            for col in range(1, max_c + 1):
                a, b = ws_n.cell(src, col), ws_n.cell(nr, col)
                sd = _style_diff(a, b)
                if sd:
                    c_style.fail(f"Inserted row {nr}, col {col}: style differs from its template row ({', '.join(sd)})")
                if (nr, col) in res.written:
                    continue
                va = a.value
                if isinstance(va, str) and va.startswith("="):
                    va = Translator(va, origin=a.coordinate).translate_formula(b.coordinate)
                if va != b.value:
                    c.fail(f"Inserted row {nr}, col {col}: value should be copied from row {src}")
    orig_rows_new = {res.row_map(r) for r in range(1, ws_o.max_row + 1)}
    for nr in range(1, ws_n.max_row + 1):
        if nr not in orig_rows_new and nr not in inserted_expected:
            if any(ws_n.cell(nr, col).value not in (None, "") for col in range(1, max_c + 1)):
                c.fail(f"Row {nr} contains data that is neither original nor an approved insertion")
    # headings explicitly
    for r in range(1, info.header_row + 1):
        for col in range(1, max_c + 1):
            if ws_o.cell(r, col).value != ws_n.cell(r, col).value:
                c.fail(f"Heading cell {ws_o.cell(r, col).coordinate} changed")
    # other sheets
    for name in wo.sheetnames:
        if name == sheet:
            continue
        a_ws, b_ws = wo[name], wn[name]
        for row in a_ws.iter_rows():
            for a in row:
                b = b_ws[a.coordinate]
                if a.value != b.value:
                    c.fail(f"{name}!{a.coordinate}: value changed")
                sd = _style_diff(a, b)
                if sd:
                    c_style.fail(f"{name}!{a.coordinate}: {', '.join(sd)} differ")
        if (a_ws.max_row, a_ws.max_column) != (b_ws.max_row, b_ws.max_column):
            c.fail(f"Sheet '{name}' dimensions changed")

    # ------------------------------------------------------------------------------------------------
    c = report.add(Check("dimensions", "Row heights, column widths, hidden rows / columns are preserved"))
    for idx in range(1, max_c + 1):
        if _col_eff(ws_o, idx) != _col_eff(ws_n, idx):
            c.fail(f"Column {get_column_letter(idx)}: width / visibility changed")
    def row_dim(ws, r):
        d = ws.row_dimensions[r] if r in ws.row_dimensions else None
        return (d.ht if d and d.customHeight else None, bool(d.hidden) if d else False,
                (d.outlineLevel or 0) if d else 0)
    for r in range(1, ws_o.max_row + 1):
        if row_dim(ws_o, r) != row_dim(ws_n, res.row_map(r)):
            c.fail(f"Row {r}: height / visibility changed")
    for nr, src in res.inserted_rows.items():
        if row_dim(ws_n, nr) != row_dim(ws_n, src):
            c.fail(f"Inserted row {nr}: height differs from its template row")

    # ------------------------------------------------------------------------------------------------
    c = report.add(Check("layout", "Merged cells, freeze panes, print / page layout, headers & footers are preserved"))
    mo = sorted(str(x) for x in ws_o.merged_cells.ranges)
    mn = sorted(str(x) for x in ws_n.merged_cells.ranges)
    mo_t = sorted(transform_range(x, ins) for x in mo)
    if mo_t != mn:
        c.fail(f"Merged cells changed: {mo} -> {mn}")
    for name in wo.sheetnames:
        a_ws, b_ws = wo[name], wn[name]
        if name != sheet and sorted(map(str, a_ws.merged_cells.ranges)) != sorted(map(str, b_ws.merged_cells.ranges)):
            c.fail(f"Sheet '{name}': merged cells changed")
        if a_ws.freeze_panes != b_ws.freeze_panes:
            c.fail(f"Sheet '{name}': freeze panes changed {a_ws.freeze_panes} -> {b_ws.freeze_panes}")
        for attr in ("page_setup", "page_margins", "print_options", "sheet_format", "protection"):
            if getattr(a_ws, attr) != getattr(b_ws, attr):
                c.fail(f"Sheet '{name}': {attr.replace('_', ' ')} changed")
        if (a_ws.oddHeader.center.text, a_ws.oddHeader.left.text, a_ws.oddHeader.right.text,
                a_ws.oddFooter.center.text, a_ws.oddFooter.left.text, a_ws.oddFooter.right.text) != \
                (b_ws.oddHeader.center.text, b_ws.oddHeader.left.text, b_ws.oddHeader.right.text,
                 b_ws.oddFooter.center.text, b_ws.oddFooter.left.text, b_ws.oddFooter.right.text):
            c.fail(f"Sheet '{name}': header / footer changed")
        va, vb = a_ws.sheet_view, b_ws.sheet_view
        for attr in ("zoomScale", "showGridLines", "rightToLeft", "view", "showRowColHeaders"):
            if getattr(va, attr) != getattr(vb, attr):
                c.fail(f"Sheet '{name}': sheet view '{attr}' changed")
        if a_ws.sheet_properties.pageSetUpPr != b_ws.sheet_properties.pageSetUpPr:
            c.fail(f"Sheet '{name}': page setup properties changed")
        if name == sheet:
            pa = a_ws.print_area
            if bool(pa) != bool(b_ws.print_area):
                c.fail("Print area changed")
            if a_ws.print_title_rows != b_ws.print_title_rows or a_ws.print_title_cols != b_ws.print_title_cols:
                c.fail("Print titles changed")
        if a_ws.protection.sheet != b_ws.protection.sheet:
            c.fail(f"Sheet '{name}': protection changed")

    c = report.add(Check("validation_rules", "Drop-down lists, conditional formats, filters and defined names are preserved"))
    dv_o = sorted(_dv_sig(dv, ins) for dv in ws_o.data_validations.dataValidation)
    dv_n = sorted(_dv_sig(dv, []) for dv in ws_n.data_validations.dataValidation)
    if dv_o != dv_n:
        c.fail("Data validations (drop-down lists) differ from the original")
    cf_o = sorted(s for cf in ws_o.conditional_formatting for s in _cf_sig(cf, ins))
    cf_n = sorted(s for cf in ws_n.conditional_formatting for s in _cf_sig(cf, []))
    if cf_o != cf_n:
        c.fail("Conditional formatting differs from the original")
    if (ws_o.auto_filter.ref and transform_range(ws_o.auto_filter.ref, ins)) != ws_n.auto_filter.ref and (
            ws_o.auto_filter.ref or ws_n.auto_filter.ref):
        c.fail("Auto-filter range changed")
    dn_o = {k: v.attr_text for k, v in wo.defined_names.items()}
    dn_n = {k: v.attr_text for k, v in wn.defined_names.items()}
    if dn_o != dn_n:
        c.fail("Defined names changed")

    # ------------------------------------------------------------------------------------------------
    raw_o, raw_n = RawBook(original), RawBook(updated)
    try:
        c = report.add(Check("raw_xml", "Raw workbook XML: every cell's resolved style, type and value match the original"))
        ro, rn = raw_o.sheet(sheet), raw_n.sheet(sheet)
        n_cmp = 0
        for (r, col), (val, formula, sty) in ro["cells"].items():
            nr = res.row_map(r)
            new = rn["cells"].get((nr, col))
            written = (nr, col) in res.written
            nval, nform, nsty = new if new else (None, None, rn_default(raw_n))
            n_cmp += 1
            if sty != nsty:
                c.fail(f"{get_column_letter(col)}{r}: resolved cell style differs in the XML")
            if not written and (val != nval or formula != nform):
                if not (val is None and nval is None):
                    c.fail(f"{get_column_letter(col)}{r}: value / formula differs in the XML")
        for (nr, col), (nval, nform, nsty) in rn["cells"].items():
            if nr in res.inserted_rows:
                src = rn["cells"].get((res.inserted_rows[nr], col))
                if src and src[2] != nsty:
                    c.fail(f"Inserted {get_column_letter(col)}{nr}: style differs from its template row in the XML")
            else:
                orig_r = _orig_row(res, nr)
                if orig_r is None:
                    continue
                if (orig_r, col) not in ro["cells"] and nval is not None and (nr, col) not in res.written:
                    c.fail(f"{get_column_letter(col)}{nr}: unexpected new value in the XML")
        for r, attrs in ro["rows"].items():
            if rn["rows"].get(res.row_map(r), (None, "0", "0", "0", "0", None)) != attrs:
                c.fail(f"Row {r}: XML row attributes (height / hidden / outline / style) differ")
        for idx in set(ro["cols"]) | set(rn["cols"]):
            if ro["cols"].get(idx) != rn["cols"].get(idx):
                c.fail(f"Column {get_column_letter(idx)}: XML column definition differs")
        report.stats["raw_cells_compared"] = n_cmp
        for name in raw_o.sheet_parts:
            if name == sheet:
                continue
            a, b = raw_o.sheet(name), raw_n.sheet(name)
            if a["cells"] != b["cells"] or a["cols"] != b["cols"] or a["rows"] != b["rows"]:
                c.fail(f"Sheet '{name}': raw XML differs from the original")
        parts_lost = [p for p in raw_o.zf.namelist() if p not in raw_n.zf.namelist()]
    finally:
        raw_o.close()
        raw_n.close()

    cw = report.add(Check("package", "Workbook package parts"))
    benign = ("docProps/", "xl/calcChain.xml", "customXml/", "xl/printerSettings/", "xl/drawings/",
              "xl/comments", "xl/theme/", "xl/worksheets/_rels/", "xl/_rels/", "_rels/", "xl/sharedStrings.xml")
    lost = [p for p in parts_lost if not p.startswith(benign)]
    for p in lost:
        cw.warn(f"Original part not carried over: {p}")
    notes_o, notes_n = _vml_notes_of(original, sheet), _vml_notes_of(updated, sheet)
    if notes_o is not None and notes_o != notes_n:
        cw.warn("Cell-comment hover boxes were re-drawn at OpenPyXL's default size (comment text and cell "
                "positions are unchanged)")
    elif notes_o:
        cw.details.append("Cell-comment boxes keep their original layout")
    
    # ------------------------------------------------------------------------------------------------
    nd_value = settings.next_day_logout_value
    rules = report.add(Check("business_rules", "Login No Show blank, Logout No Show blank, NextDayLogout = "
                                               f"{nd_value} only for shifts that end on the next day"))
    cols = info.columns
    writer = info.writer
    updated_rows = 0
    for t in res.targets:
        emp_map = (roster_employees.get(t["roster_key"]) or {}).get("_shift_map") or shift_map
        for rng, row in zip(t["ranges"], t["rows"]):
            updated_rows += 1
            who = f"{t['employee_name']} row {row}"
            for fld in ("login_noshow", "logout_noshow"):
                if fld in cols and not _blank(ws_n.cell(row, cols[fld]).value):
                    rules.fail(f"{who}: {fld.replace('_', ' ')} must be blank but holds "
                               f"{_fmt(ws_n.cell(row, cols[fld]).value)}")
            if "next_day_logout" in cols:
                v = ws_n.cell(row, cols["next_day_logout"]).value
                if emp_map.next_day_logout(rng["shift"]):
                    if v != nd_value:
                        rules.fail(f"{who}: {rng['shift']} ends on the next day and must have NextDayLogout = {nd_value}")
                elif not _blank(v):
                    rules.fail(f"{who}: {rng['shift']} must have NextDayLogout blank but holds {_fmt(v)}")
    # NextDayLogout 'Y' / Login / Logout NoShow must not have been touched for anyone else
    untouched_rows = {res.row_map(r) for r in range(info.first_data_row, ws_o.max_row + 1)} - {
        r for t in res.targets for r in t["rows"]}
    for r in sorted(untouched_rows):
        for fld in ("login_noshow", "logout_noshow", "next_day_logout"):
            if fld in cols:
                o = ws_o.cell(_orig_row(res, r) or r, cols[fld]).value
                n = ws_n.cell(r, cols[fld]).value
                if o != n:
                    rules.fail(f"Row {r} (not an approved employee): {fld.replace('_', ' ')} was modified")
    report.stats["rows_written"] = updated_rows

    # ------------------------------------------------------------------------------------------------
    rec = report.add(Check("roster_reconstruction",
                           "Generated rows reproduce the roster day by day (dates, shifts, weekly offs)"))
    for t in res.targets:
        r_emp = roster_employees.get(t["roster_key"])
        if not r_emp:
            rec.fail(f"{t['employee_name']}: roster entry missing for reconstruction")
            continue
        expected = {date.fromisoformat(d): (code, kind) for d, code, kind in r_emp["_days"]}
        # days inside a same-shift row that the roster marks differently (leave, holiday, changed weekly off);
        # they are reported to the user and allowed only when the roster really has that code on that day
        allowed = {date.fromisoformat(x["date"]): norm_code(x["code"])
                   for rg in r_emp.get("ranges", []) for x in rg.get("exceptions", [])}
        covered: dict[date, str] = {}
        for rng, row in zip(t["ranges"], t["rows"]):
            f_val = ws_n.cell(row, cols["from_date"]).value
            t_val = ws_n.cell(row, cols["to_date"]).value
            try:
                d0, d1 = _to_date(f_val, writer.get("from_date")), _to_date(t_val, writer.get("to_date"))
            except ValueError:
                rec.fail(f"{t['employee_name']} row {row}: unreadable dates {f_val!r} / {t_val!r}")
                continue
            if d1 < d0:
                rec.fail(f"{t['employee_name']} row {row}: To Date is before From Date")
                continue
            offs = set()
            for i in (1, 2, 3):
                if f"weekly_off{i}" in cols:
                    v = ws_n.cell(row, cols[f"weekly_off{i}"]).value
                    if not _blank(v):
                        offs.add(_weekday_index(str(v)))
            login = _hhmm(ws_n.cell(row, cols["login_time"]).value) if "login_time" in cols else None
            logout = _hhmm(ws_n.cell(row, cols["logout_time"]).value) if "logout_time" in cols else None
            # the written times must be exactly the times defined for the roster's shift code (saved mapping,
            # or the timings written in the roster itself) - checked from the output cells, not from the plan
            want = (r_emp.get("_shift_map") or shift_map).times(rng["shift"])
            if "login_time" in cols and "logout_time" in cols and (want is None or (login, logout) != tuple(want)):
                rec.fail(f"{t['employee_name']} row {row}: login/logout {login}-{logout} do not map to shift "
                         f"{rng['shift']}")
            d = d0
            while d <= d1:
                if d in covered:
                    rec.fail(f"{t['employee_name']}: {d:%d/%m/%Y} is covered by more than one row")
                covered[d] = "WO" if d.weekday() in offs else norm_code(rng["shift"])
                d = date.fromordinal(d.toordinal() + 1)
        for d, got in covered.items():
            exp = expected.get(d)
            if exp is None:
                rec.fail(f"{t['employee_name']}: {d:%d/%m/%Y} is not part of the roster")
                continue
            exp_code = "WO" if exp[1] == "weekly_off" else norm_code(exp[0])
            if got != exp_code and allowed.get(d) != norm_code(exp[0]):
                rec.fail(f"{t['employee_name']} {d:%d/%m/%Y}: roster has {exp_code}, generated rows give {got}")
        for d, (code, kind) in expected.items():
            if d not in covered and kind == "shift":
                rec.fail(f"{t['employee_name']}: working day {d:%d/%m/%Y} ({code}) is not covered by any row")
    report.stats["employees_checked"] = len(res.targets)
    report.stats["approved_employees"] = len(approved_roster_keys)
    return report


# ---------------------------------------------------------------------------------------------
def _vml_notes_of(path: Path, sheet: str):
    from .updater import _sheet_vml, vml_notes
    with zipfile.ZipFile(path) as zf:
        part = _sheet_vml(zf, sheet)
        return vml_notes(zf.read(part)) if part and part in zf.namelist() else None


def rn_default(raw: RawBook) -> Any:
    return raw.default_style


def _orig_row(res: ApplyResult, new_row: int) -> int | None:
    """Inverse of ``ApplyResult.row_map``."""
    if new_row in res.inserted_rows:
        return None
    shift = 0
    for idx, n in res.insertions:
        # rows inserted before original index idx occupy new rows [idx+shift, idx+shift+n)
        if new_row >= idx + shift + n:
            shift += n
        else:
            break
    return new_row - shift


def _to_date(v: Any, spec: dict[str, Any] | None) -> date:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return datetime.strptime(str(v).strip(), (spec or {}).get("format", "%d/%m/%Y")).date()


def _hhmm(v: Any) -> str | None:
    if isinstance(v, (time, datetime)):
        return v.strftime("%H:%M")
    if _blank(v):
        return None
    return str(v).strip()


def _weekday_index(name: str) -> int:
    n = name.strip().lower()[:3]
    return ["mon", "tue", "wed", "thu", "fri", "sat", "sun"].index(n)
