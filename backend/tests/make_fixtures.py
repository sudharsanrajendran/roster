"""Generators for realistic test workbooks (used only by the tests - never by the application)."""
from __future__ import annotations

import calendar
from datetime import date, datetime
from pathlib import Path
from typing import Iterable

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Protection, Side
from openpyxl.worksheet.datavalidation import DataValidation

DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
SHIFT_FILL = {"1S": "FFE699", "2S": "A9D08E", "3S": "8EA9DB", "H": "FFFF00"}


def expand(spec: str) -> list[str]:
    """'WO*2 2S*5' -> ['WO','WO','2S','2S','2S','2S','2S']"""
    out: list[str] = []
    for tok in spec.split():
        if "*" in tok:
            code, n = tok.split("*")
            out += [code] * int(n)
        else:
            out.append(tok)
    return out


# Standard January-2027 patterns (1 Jan 2027 is a Friday)
PATTERNS = {
    # 2S Sun-Thu with Fri/Sat off for three weeks, then 1S           -> 2 ranges
    "alice": "WO*2 2S*5 WO*2 2S*5 WO*2 2S*5 WO*2 1S*5 WO*2 1S",
    # night shift, Fri/Sat off, whole month                         -> 1 range
    "bob": "WO*2 3S*5 WO*2 3S*5 WO*2 3S*5 WO*2 3S*5 WO*2 3S",
    # 1S then 3S, weekly-off pattern changes once                    -> 3 ranges
    "carol": "2S*2 WO*2 1S*3 WO*2 1S*5 WO*2 1S*5 WO*2 3S*5 WO*2 3S",
    # holiday and a leave day (cannot be expressed in RosterData)
    "dave": "H WO 2S*5 WO*2 2S CL 2S*3 WO*2 2S*5 WO*2 2S*5 WO*2 2S",
    # odd code
    "erin": "WO*2 2S*5 WO*2 2S*2 XX 2S*2 WO*2 2S*5 WO*2 2S*5 WO*2 2S",
}


def build_roster(path: Path, employees: dict[str, str | list[str]], *, year: int = 2027, month: int = 1,
                 layout: str = "classic", sheet_name: str = "Jan", extra_noise_sheet: bool = False) -> Path:
    """layout:
    classic  - merged month title row 1, weekdays row 2, day numbers row 3, names in column A
    shifted  - 3 junk rows on top, names in column C with header, real dates in row 8, no title
    monthname - no title; month only in the sheet name; year must be inferred from the weekday row
    """
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_name
    ndays = calendar.monthrange(year, month)[1]
    if layout == "classic":
        name_col, first_col, header_row, wk_row = 1, 2, 3, 2
        ws.cell(1, 2, f"{calendar.month_name[month]} {year}")
        ws.merge_cells(start_row=1, start_column=2, end_row=1, end_column=1 + ndays)
        first_data = 4
    elif layout == "shifted":
        ws.cell(1, 1, "NOC Operations - Confidential")
        ws.cell(2, 1, "Prepared by: Shift Manager")
        name_col, first_col, header_row, wk_row = 3, 5, 8, 7
        ws.cell(header_row, name_col, "Employee Name")
        ws.cell(header_row, 1, "S.No")
        ws.cell(header_row, 2, "Emp ID")
        first_data = 9
    elif layout == "monthname":
        name_col, first_col, header_row, wk_row = 1, 2, 2, 1
        first_data = 3
    else:
        raise ValueError(layout)
    for i in range(ndays):
        d = date(year, month, i + 1)
        col = first_col + i
        ws.cell(wk_row, col, d.strftime("%a").upper())
        ws.cell(header_row, col, datetime(d.year, d.month, d.day) if layout == "shifted" else i + 1)
    last_col = first_col + ndays - 1
    ws.cell(wk_row if layout != "classic" else 2, last_col + 2, "CL")
    for n, (name, spec) in enumerate(employees.items()):
        r = first_data + n
        codes = expand(spec) if isinstance(spec, str) else spec
        assert len(codes) == ndays, f"{name}: {len(codes)} codes for {ndays} days"
        ws.cell(r, name_col, name)
        if layout == "shifted":
            ws.cell(r, 1, n + 1)
            ws.cell(r, 2, f"E{1000 + n}")
        for i, code in enumerate(codes):
            c = ws.cell(r, first_col + i, code)
            if code in SHIFT_FILL:
                c.fill = PatternFill("solid", fgColor=SHIFT_FILL[code])
        ws.cell(r, last_col + 2, f'=COUNTIF({ws.cell(r, first_col).coordinate}:{ws.cell(r, last_col).coordinate}, "CL")')
    if extra_noise_sheet:
        legend = wb.create_sheet("Legend")
        legend["A1"], legend["A2"] = "Code", "Meaning"
        legend["A3"], legend["B3"] = "1S", "Morning"
    wb.save(path)
    return path


def build_template(path: Path, employees: Iterable[tuple[str, str]], *, date_mode: str = "text",
                   prefill: dict[str, dict[str, object]] | None = None, with_formula: bool = False,
                   weekday_dv: str = "full", extra_columns: bool = False, header_row: int = 2) -> Path:
    """A RosterData upload template with deliberately rich formatting so that preservation can be tested.

    ``prefill`` maps employee name -> {header: value} applied to that employee's row.
    """
    prefill = prefill or {}
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet0"
    hidden = wb.create_sheet("__hidden__")
    hidden["A1"] = "DLF - Porur"
    hidden.sheet_state = "hidden"
    from openpyxl.workbook.defined_name import DefinedName
    wb.defined_names["_OfficeNameFormulaList_"] = DefinedName("_OfficeNameFormulaList_", attr_text="__hidden__!$A$1:$A$1")

    ws["A1"] = "Roster Details Upload"
    ws["A1"].font = Font(name="Arial", size=16, bold=True, color="FF1F4E78")
    ws["A1"].fill = PatternFill("solid", fgColor="FFEADE")
    ws.merge_cells("A1:E1")
    headers = ["Employee No *", "EmployeeName", "From Date *", "To Date *", "Login Office Location",
               "Logout Office Location", "LoginTime", "LogoutTime", "LoginNoShow(Y/N)", "LogoutNoShow(Y/N)",
               "NextDayLogout(Y/N)", "Weekly Off1", "Weekly Off2", "Weekly Off3"]
    if extra_columns:
        headers.append("Department")
    thin = Side(style="thin", color="FF999999")
    for i, h in enumerate(headers, start=1):
        c = ws.cell(header_row, i, h)
        c.font = Font(name="Arial", size=10, bold=True, color="FFFFFFFF")
        c.fill = PatternFill("solid", fgColor="FF2F5597")
        c.border = Border(left=thin, right=thin, top=thin, bottom=thin)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[c.column_letter].width = 22 + i
    ws.cell(header_row, 3).comment = Comment("dd/mm/yyyy in Text format" if date_mode == "text" else "date", "NPOI")
    ws.cell(header_row, 4).comment = Comment("dd/mm/yyyy in Text format" if date_mode == "text" else "date", "NPOI")
    ws.cell(header_row, 7).comment = Comment("Time in HH:mm 24 hrs format", "NPOI")
    ws.cell(header_row, 8).comment = Comment("Time in HH:mm 24 hrs format", "NPOI")
    ws.freeze_panes = ws.cell(header_row + 1, 1).coordinate
    ws.row_dimensions[header_row].height = 30

    first = header_row + 1
    stripe = PatternFill("solid", fgColor="FFF2F2F2")
    for n, (no, name) in enumerate(employees):
        r = first + n
        values = {"Employee No *": no, "EmployeeName": name, "Login Office Location": "DLF - Porur",
                  "Logout Office Location": "DLF - Porur"}
        if extra_columns:
            values["Department"] = "NOC"
        values.update(prefill.get(name, {}))
        for i, h in enumerate(headers, start=1):
            c = ws.cell(r, i)
            c.font = Font(name="Calibri", size=11, italic=(n % 5 == 0))
            c.border = Border(left=thin, right=thin, top=thin, bottom=thin)
            c.alignment = Alignment(vertical="center", horizontal="left")
            if n % 2:
                c.fill = stripe
            if h in ("From Date *", "To Date *") and date_mode == "date":
                c.number_format = "dd/mm/yyyy"
            elif h in ("LoginTime", "LogoutTime") and date_mode == "date":
                c.number_format = "hh:mm"
            elif h in ("From Date *", "To Date *", "LoginTime", "LogoutTime"):
                c.number_format = "@"
            if h in values:
                c.value = values[h]
        if n % 7 == 3:
            ws.row_dimensions[r].height = 22
    last = first + n
    if with_formula:
        ws.cell(last + 2, 1, f"=COUNTA(A{first}:A{last})")
    day_list = ",".join(DAYS) if weekday_dv == "full" else ",".join(d[:3] for d in DAYS)
    for col in "LMN":
        dv = DataValidation(type="list", formula1=f'"{day_list}"', allow_blank=True, showErrorMessage=True,
                            errorTitle="Wrong Week Day", error="Please select a week day from the list")
        dv.add(f"{col}{first}:{col}32768")
        ws.add_data_validation(dv)
    dv = DataValidation(type="list", formula1="_OfficeNameFormulaList_", allow_blank=True)
    dv.add(f"E{first}:F32768")
    ws.add_data_validation(dv)
    ws.conditional_formatting.add(f"K{first}:K{first + 400}",
                                  CellIsRule(operator="equal", formula=['"Y"'], fill=PatternFill("solid", bgColor="FFC7CE")))
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.oddHeader.center.text = "Roster Upload"
    ws.oddFooter.right.text = "Page &P"
    ws.protection.sheet = False
    ws.sheet_properties.tabColor = "1072BA"
    wb.save(path)
    return path


def names_to_template(names: list[str], start: int = 100) -> list[tuple[str, str]]:
    return [(str(start + i), n) for i, n in enumerate(names)]
