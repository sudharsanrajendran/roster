"""Universal roster support - synthetic layouts A-H, saved matches, one-click flow and privacy.

Every workbook here is generated with obviously fictional names, ids and phone numbers.
"""
from __future__ import annotations

import calendar
import io
import json
from datetime import date, datetime

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from make_fixtures import PATTERNS, build_roster, build_template, expand


# ------------------------------------------------------------------------------------------------
# helpers
# ------------------------------------------------------------------------------------------------
def autorun(api, **extra):
    r = api.c.post("/api/auto-run", json={**api.body, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def approve(api, run, **extra):
    r = api.c.post("/api/process", json={**api.body, **extra, "approved": True, "selected_keys": None,
                                         "allow_row_insertion": run["allow_row_insertion"],
                                         "plan_hash": run["plan"]["plan_hash"]})
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["success"], res
    return res


def download(api, res):
    r = api.c.get(f"/api/download/{res['file_id']}")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats")
    return load_workbook(io.BytesIO(r.content))


def rows_by_name(ws, name_col: int, first_row: int):
    out: dict[str, list[int]] = {}
    for r in range(first_row, ws.max_row + 1):
        v = ws.cell(r, name_col).value
        if v:
            out.setdefault(str(v).strip(), []).append(r)
    return out


def sig(c):
    """Comparable signature of a cell (openpyxl style proxies never compare equal across workbooks)."""
    return (c.value, repr(c.font), repr(c.fill), repr(c.border), repr(c.alignment), c.number_format)


def sheet_of(run, used=True):
    return [s for s in run["detection"]["roster"]["sheets"] if s["used"] == used]


# ------------------------------------------------------------------------------------------------
# Test A - NOC-style roster (classic layout)
# ------------------------------------------------------------------------------------------------
def test_A_noc_roster_one_click(api, standard_files):
    roster, template = standard_files
    api.upload(roster, template)
    run = autorun(api)
    s = sheet_of(run)[0]
    assert (s["month"], s["year"]) == (1, 2027) and s["name_column"] == "A" and s["date_columns"] == "B–AF"
    assert run["stats"]["employees_detected"] == 5 and run["stats"]["employees_matched"] == 4
    assert {x["roster_name"] for x in run["plan"]["skipped"]} == {"Zed Zebra"}      # not in RosterData -> skipped
    assert run["can_approve"] and run["dry_run_validation"]["passed"]
    assert [st["status"] for st in run["steps"][-2:]] == ["pending", "pending"]   # waits for approval
    res = approve(api, run)
    wb = download(api, res)
    names = rows_by_name(wb["Sheet0"], 2, 3)
    assert "Zed Zebra" not in names and len(names["Bob Baker"]) == 1          # no record created / duplicated


# ------------------------------------------------------------------------------------------------
# Test B - AWS-style roster: Team column, phone numbers, "JAN : 2027" title, legend rows
# ------------------------------------------------------------------------------------------------
def build_aws_like(path, people, year=2027, month=1):
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    nd = calendar.monthrange(year, month)[1]
    ws["A1"], ws["B1"] = "Team", "Employee Details"
    ws.merge_cells("B1:C1")
    ws.cell(1, 4, f"{calendar.month_abbr[month].upper()} : {year}")
    ws.merge_cells(start_row=1, start_column=4, end_row=1, end_column=3 + nd)
    for i in range(nd):
        d = date(year, month, i + 1)
        ws.cell(2, 4 + i, d.strftime("%a").upper())
        ws.cell(3, 4 + i, i + 1)
    r = 4
    for team, name, phone, spec in people:
        ws.cell(r, 1, team)
        ws.cell(r, 2, name)
        ws.cell(r, 3, phone)
        for i, code in enumerate(expand(spec)):
            ws.cell(r, 4 + i, code)
        r += 1
    legend = ["First Shift(1S) 06:30 AM to 03:30 PM (IST)", "Second Shift(2S) 01:30 PM to 10:30 PM (IST)",
              "Night Shift(NX) 10:00 PM to 07:00 AM (IST)"]
    for text in legend:                       # legend rows with head counts in the day columns
        ws.cell(r, 1, text)
        for i in range(nd):
            ws.cell(r, 4 + i, (i % 3) + 1)
        r += 1
    wb.save(path)
    return path


def test_B_aws_roster_detects_name_column_not_team_and_never_reads_phones(api, tmp_path):
    people = [
        ("OPS ALPHA", "Test Person One", 9000000001, "HL wo wo PL 2S*3 PL wo wo 2S*5 wo wo 2S*5 wo wo 2S HL 2S*3 wo wo"),
        ("OPS ALPHA", "Test Person Two", 9000000002, "NX wo wo 2S*5 wo wo 2S*4 CO wo wo 2S*5 wo wo 1S*4 CO wo wo"),
        ("OPS BETA", "Test Person Three", 9000000003, "wo wo 1S*5 wo wo 1S*5 wo wo 1S*5 wo wo NX*4 CO wo wo 1S"),
    ]
    roster = build_aws_like(tmp_path / "AWS_like.xlsx", people)
    template = build_template(tmp_path / "RD.xlsx", [("50001", "Test Person One"), ("50002", "Test Person Two"),
                                                      ("50003", "Test Person Three"), ("50004", "Unrelated Person")])
    api.upload(roster, template)
    run = autorun(api)
    s = sheet_of(run)[0]
    assert s["name_column"] == "B" and s["name_header"] == "Employee Details"      # not the Team column
    assert s["id_column"] is None                                                  # phone column ignored
    assert (s["month"], s["year"]) == (1, 2027) and s["date_columns"] == "D–AH" and s["employees"] == 3
    codes = {c["code"]: c for c in run["detection"]["codes"]}
    assert codes["HL"]["type"] == "holiday" and codes["PL"]["type"] == "leave" and codes["CO"]["type"] == "leave"
    assert codes["WO"]["type"] == "weekly_off"
    # NX is not in the saved mapping: its time comes from the roster's own legend; it crosses midnight
    assert (codes["NX"]["type"], codes["NX"]["login"], codes["NX"]["logout"]) == ("shift", "22:00", "07:00")
    assert codes["NX"]["source"] == "roster legend" and codes["NX"]["next_day_logout"] is True
    # saved 1S (06:30-15:30) agrees with the legend -> nothing to report
    assert not any(c["code"] == "1S" for c in run["detection"]["legend_conflicts"])
    assert run["stats"]["employees_matched"] == 3 and run["can_approve"]
    # privacy: phone numbers never leave the server
    assert "9000000001" not in json.dumps(run)
    assert "9000000001" not in json.dumps(api.analyze())
    res = approve(api, run)
    wb = download(api, res)
    ws = wb["Sheet0"]
    nd = {ws.cell(r, 2).value: ws.cell(r, 11).value for r in range(3, ws.max_row + 1) if ws.cell(r, 2).value}
    assert ws.cell(rows_by_name(ws, 2, 3)["Unrelated Person"][0], 3).value is None   # unrelated untouched
    two = [r for r in range(3, ws.max_row + 1) if ws.cell(r, 2).value == "Test Person Two"]
    assert ws.cell(two[0], 7).value == "22:00" and ws.cell(two[0], 11).value == "Y"     # NX first range
    assert all(ws.cell(r, 11).value is None for r in two[1:])                       # 2S/1S: blank, never N
    assert nd  # sanity


# ------------------------------------------------------------------------------------------------
# Test C - different column positions; employee id column used for exact matching
# ------------------------------------------------------------------------------------------------
def test_C_different_column_positions_and_employee_id_matching(api, tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Schedule"
    ws["A1"] = "Infrastructure Team"
    ws["A2"] = "Roster for April 2027"
    year, month, nd = 2027, 4, 30
    hdr = 6
    for col, text in {1: "S.No", 2: "Emp ID", 3: "Department", 5: "Associate Name", 6: "Location"}.items():
        ws.cell(hdr, col, text)
    for i in range(nd):
        d = date(year, month, i + 1)
        ws.cell(hdr - 1, 8 + i, d.strftime("%A"))
        ws.cell(hdr, 8 + i, datetime(year, month, i + 1))
    spec = "1S*2 WO*2 1S*5 WO*2 1S*5 WO*2 1S*5 WO*2 1S*5"          # Apr 1 2027 = Thursday
    people = [("E2001", "A. Kumar"), ("E2002", "Meena Iyer"), ("E2003", "Unknown Newjoiner")]
    for n, (eid, name) in enumerate(people):
        r = hdr + 1 + n
        ws.cell(r, 1, n + 1)
        ws.cell(r, 2, eid)
        ws.cell(r, 3, "Infrastructure")
        ws.cell(r, 5, name)
        ws.cell(r, 6, "Chennai")
        for i, code in enumerate(expand(spec)):
            ws.cell(r, 8 + i, code)
    roster = tmp_path / "infra.xlsx"
    wb.save(roster)
    template = build_template(tmp_path / "RD.xlsx", [("E2001", "Arun Kumar"), ("E2002", "Meena Iyer"),
                                                      ("E2009", "Someone Else")])
    api.upload(roster, template)
    run = autorun(api)
    s = sheet_of(run)[0]
    assert s["name_column"] == "E" and s["id_column"] == "B" and s["date_columns"] == "H–AK"
    assert (s["month"], s["year"]) == (4, 2027) and s["header_row"] == 6
    m = {x["roster_name"]: x for x in run["plan"]["matching"]["matches"]}
    assert m["A. Kumar"]["status"] == "matched" and m["A. Kumar"]["message"] == "Employee ID match"
    assert m["A. Kumar"]["matched"]["name"] == "Arun Kumar"
    assert m["Unknown Newjoiner"]["status"] == "not_found"                      # skipped, never created
    res = approve(api, run)
    ws2 = download(api, res)["Sheet0"]
    names = rows_by_name(ws2, 2, 3)
    assert "Unknown Newjoiner" not in names and ws2.cell(names["Arun Kumar"][0], 3).value == "01/04/2027"


# ------------------------------------------------------------------------------------------------
# Test D - different worksheet names, a non-roster sheet first, month from a title sentence
# ------------------------------------------------------------------------------------------------
def test_D_different_sheet_names(api, tmp_path):
    wb = Workbook()
    notes = wb.active
    notes.title = "Read Me"
    notes["A1"] = "Shift codes: see legend. Contact the lead for swaps."
    ws = wb.create_sheet("Support Q1")
    ws["A1"] = "Technical Support Team Schedule - March 2027"
    year, month, nd = 2027, 3, 31
    ws["A3"] = "Staff Name"
    for i in range(nd):
        ws.cell(2, 2 + i, date(year, month, i + 1).strftime("%a"))
        ws.cell(3, 2 + i, i + 1)
    spec = "1S*5 WO*2 " * 4 + "1S*3"                         # Mar 1 2027 = Monday
    for n, name in enumerate(["Ravi Test", "Sara Test"]):
        for i, code in enumerate(expand(spec)):
            ws.cell(4 + n, 2 + i, code)
        ws.cell(4 + n, 1, name)
    roster = tmp_path / "support.xlsx"
    wb.save(roster)
    template = build_template(tmp_path / "RD.xlsx", [("70001", "Ravi Test"), ("70002", "Sara Test")])
    api.upload(roster, template)
    run = autorun(api)
    used = sheet_of(run)
    assert [s["sheet"] for s in used] == ["Support Q1"]
    assert (used[0]["month"], used[0]["year"]) == (3, 2027) and used[0]["name_header"] == "Staff Name"
    assert run["stats"]["employees_matched"] == 2 and run["can_approve"]
    approve(api, run)


# ------------------------------------------------------------------------------------------------
# Test E - several shift changes with company-specific codes defined only in the roster legend
# ------------------------------------------------------------------------------------------------
def test_E_multiple_shift_changes_with_custom_codes(api, tmp_path):
    spec = "M*5 WO*2 M*3 E*2 WO*2 E*5 WO*2 N*5 WO*2 N*3"     # Jan 2027, starts on a Friday
    roster = build_roster(tmp_path / "noc.xlsx", {"Kavya Test": spec})
    wb = load_workbook(roster)
    ws = wb["Jan"]
    ws.cell(10, 1, "M - 06:00 to 14:00")
    ws.cell(11, 1, "E - 14:00 to 22:00")
    ws.cell(12, 1, "N - 22:00 to 06:00")
    wb.save(roster)
    template = build_template(tmp_path / "RD.xlsx", [("80001", "Kavya Test"), ("80002", "Other Test")])
    api.upload(roster, template)
    run = autorun(api)
    rows = [r for r in run["plan"]["rows"] if r["employee_name"] == "Kavya Test"]
    got = [(r["new_shift"], r["start_date"], r["end_date"], r["login"], r["logout"], r["next_day_logout"]) for r in rows]
    assert got == [
        ("M", "2027-01-01", "2027-01-05", "06:00", "14:00", False),
        ("M", "2027-01-08", "2027-01-10", "06:00", "14:00", False),
        ("E", "2027-01-11", "2027-01-12", "14:00", "22:00", False),   # shift change without an off day
        ("E", "2027-01-15", "2027-01-19", "14:00", "22:00", False),
        ("N", "2027-01-22", "2027-01-26", "22:00", "06:00", True),      # crosses midnight -> Y
        ("N", "2027-01-29", "2027-01-31", "22:00", "06:00", True),
    ]
    assert all(r["weekly_off"] == [] for r in rows)
    assert run["stats"]["date_ranges"] == 6 and run["stats"]["rows_to_insert"] == 5
    res = approve(api, run)
    ws2 = download(api, res)["Sheet0"]
    k = rows_by_name(ws2, 2, 3)["Kavya Test"]
    assert [ws2.cell(r, 11).value for r in k] == [None, None, None, None, "Y", "Y"]
    assert len(rows_by_name(ws2, 2, 3)["Other Test"]) == 1


# ------------------------------------------------------------------------------------------------
# Test F - duplicate names are never resolved automatically
# ------------------------------------------------------------------------------------------------
def test_F_duplicate_names_are_reviewed_not_guessed(api, tmp_path):
    roster = build_roster(tmp_path / "r.xlsx", {"Priya Test": PATTERNS["alice"], "Rahul Test": PATTERNS["bob"],
                                                "Anita Test": PATTERNS["alice"]})
    wb = load_workbook(roster)
    wb["Jan"].cell(7, 1, "Priya Test")                       # second roster row with the same name
    for i, code in enumerate(expand(PATTERNS["bob"])):
        wb["Jan"].cell(7, 2 + i, code)
    wb.save(roster)
    template = build_template(tmp_path / "RD.xlsx", [("90001", "Priya Test"), ("90002", "Rahul Test"),
                                                      ("90003", "Rahul Test"), ("90004", "Anita Test")])
    api.upload(roster, template)
    run = autorun(api)
    st = {x["roster_key"]: x["status"] for x in run["plan"]["matching"]["matches"]}
    assert sum(1 for k, v in st.items() if k.startswith("priya test") and v == "ambiguous") == 2
    assert st["rahul test"] == "ambiguous" and st["anita test"] == "matched"
    assert {x["roster_name"] for x in run["review"]} >= {"Rahul Test"}
    assert run["stats"]["employees_selected"] == 1
    res = approve(api, run)
    ws = download(api, res)["Sheet0"]
    for r in range(3, 7):
        if ws.cell(r, 2).value in ("Priya Test", "Rahul Test"):
            assert ws.cell(r, 3).value is None                 # untouched


# ------------------------------------------------------------------------------------------------
# Test G - another month and a leap year (February 2028, 29 days), month only in the sheet name
# ------------------------------------------------------------------------------------------------
def test_G_leap_year_february_from_sheet_name(api, tmp_path):
    spec = "1S*4 WO*2 1S*5 WO*2 1S*5 WO*2 1S*5 WO*2 1S*2"
    roster = build_roster(tmp_path / "feb.xlsx", {"Leap Test": spec}, year=2028, month=2, layout="monthname",
                          sheet_name="Feb 2028")
    template = build_template(tmp_path / "RD.xlsx", [("60001", "Leap Test")])
    api.upload(roster, template)
    run = autorun(api)
    s = sheet_of(run)[0]
    assert (s["month"], s["year"]) == (2, 2028) and s["period"] == {"start": "2028-02-01", "end": "2028-02-29"}
    assert run["plan"]["rows"][-1]["end_date"] == "2028-02-29"
    approve(api, run)


def test_G_conflicting_month_asks_for_confirmation(api, tmp_path):
    roster = build_roster(tmp_path / "r.xlsx", {"Alice Archer": PATTERNS["alice"]}, sheet_name="March")
    template = build_template(tmp_path / "RD.xlsx", [("1", "Alice Archer")])
    api.upload(roster, template)
    run = autorun(api)                                  # title says January 2027, sheet name says March
    assert run["needs_mapping"] and not run["can_approve"]
    assert any("Conflicting month/year" in i["message"] for s in run["detection"]["roster"]["sheets"] for i in s["issues"])
    run2 = autorun(api, roster_mapping={"March": {"month": 1, "year": 2027}})   # user confirms visually
    assert run2["can_approve"]


# ------------------------------------------------------------------------------------------------
# Test H - RosterData template with a different layout and formatting
# ------------------------------------------------------------------------------------------------
def build_custom_template(path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Shift Upload"
    ws["A1"] = "Workforce Shift Upload"
    ws["A1"].font = Font(name="Georgia", size=18, bold=True, italic=True, color="FF7030A0")
    ws.merge_cells("A1:H1")
    ws["A2"] = "Fill one row per date range"
    ws["A2"].font = Font(name="Verdana", size=9, color="FF808080")
    headers = ["Associate ID", "Associate Name", "Start Date", "End Date", "Shift Start", "Shift End",
               "Week Off 1", "Week Off 2", "Remarks"]
    thick = Side(style="medium", color="FF000080")
    for i, h in enumerate(headers, start=1):
        c = ws.cell(4, i, h)
        c.font = Font(name="Tahoma", size=11, bold=True, color="FFFFFF00")
        c.fill = PatternFill("solid", fgColor="FF203864")
        c.border = Border(bottom=thick)
        c.alignment = Alignment(horizontal="center", wrap_text=True)
        ws.column_dimensions[c.column_letter].width = 12 + 2 * i
    people = [("A100", "Hana Test"), ("A101", "Ivan Test"), ("A102", "Unrelated Test")]
    for n, (no, name) in enumerate(people):
        r = 5 + n
        ws.cell(r, 1, no)
        ws.cell(r, 2, name)
        ws.cell(r, 9, "keep me")
        for col in range(1, 10):
            ws.cell(r, col).font = Font(name="Consolas", size=10, color="FF006100")
            ws.cell(r, col).fill = PatternFill("solid", fgColor="FFE2EFDA" if n % 2 else "FFFFFFFF")
        ws.row_dimensions[r].height = 19
    ws.column_dimensions["I"].hidden = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.print_options.gridLines = True
    ws.oddHeader.left.text = "Confidential"
    ws.oddFooter.center.text = "Page &P of &N"
    wb.save(path)
    return path


def test_H_rosterdata_with_different_formatting_is_preserved(api, tmp_path):
    roster = build_roster(tmp_path / "r.xlsx", {"Hana Test": PATTERNS["alice"], "Ivan Test": PATTERNS["bob"]})
    template = build_custom_template(tmp_path / "Custom.xlsx")
    api.upload(roster, template)
    run = autorun(api)
    rd = run["detection"]["rosterdata"]
    assert rd["sheet"] == "Shift Upload" and rd["header_row"] == 4
    assert {"employee_no", "employee_name", "from_date", "to_date", "login_time", "logout_time",
            "weekly_off1", "weekly_off2"} <= set(rd["columns"])
    assert run["can_approve"], run["blockers"]
    res = approve(api, run)
    out = download(api, res)["Shift Upload"]
    orig = load_workbook(template)["Shift Upload"]
    # titles, header styles, widths, hidden column, print settings, header/footer: unchanged
    for coord in ("A1", "A2", "A4", "E4", "I4"):
        assert sig(orig[coord]) == sig(out[coord]), coord
    assert {str(r) for r in out.merged_cells.ranges} == {"A1:H1"}
    for col in "ABCDEFGHI":
        assert orig.column_dimensions[col].width == out.column_dimensions[col].width
    assert out.column_dimensions["I"].hidden
    assert out.page_setup.orientation == "landscape" and out.print_options.gridLines
    assert out.oddHeader.left.text == "Confidential" and out.oddFooter.center.text == "Page &P of &N"
    # unrelated employee row: values and formatting identical
    names = rows_by_name(out, 2, 5)
    u_new, u_old = names["Unrelated Test"][0], rows_by_name(orig, 2, 5)["Unrelated Test"][0]
    for col in range(1, 10):
        assert sig(orig.cell(u_old, col)) == sig(out.cell(u_new, col))
    # updated employee: data written, row formatting kept, untouched 'Remarks' column kept
    h = names["Hana Test"][0]
    assert out.cell(h, 3).value == "03/01/2027" and out.cell(h, 5).value == "13:30"   # 01-02 are WO
    assert repr(out.cell(h, 2).font) == repr(orig.cell(5, 2).font) and out.cell(h, 9).value == "keep me"
    assert out.row_dimensions[h].height == orig.row_dimensions[5].height


# ------------------------------------------------------------------------------------------------
# Saved (remembered) employee matches
# ------------------------------------------------------------------------------------------------
def test_saved_matches_are_reused_next_month_and_editable(api, tmp_path):
    roster = build_roster(tmp_path / "r.xlsx", {"Vig Test": PATTERNS["alice"], "Bob Baker": PATTERNS["bob"]})
    template = build_template(tmp_path / "RD.xlsx", [("900001", "Vig Test Rajan"), ("900002", "Vig Test Ellan"),
                                                      ("200", "Bob Baker")])
    api.upload(roster, template)
    run = autorun(api)
    item = next(x for x in run["review"] if x["roster_name"] == "Vig Test")
    assert {c["name"] for c in item["candidates"]} == {"Vig Test Rajan", "Vig Test Ellan"}
    # user confirms on the main page -> saved
    r = api.c.post("/api/employee-mappings", json={"roster_name": "Vig Test", "employee_no": "900001",
                                                   "employee_name": "Vig Test Rajan"})
    assert r.status_code == 200
    run = autorun(api)
    m = {x["roster_name"]: x for x in run["plan"]["matching"]["matches"]}
    assert m["Vig Test"]["status"] == "saved" and m["Vig Test"]["matched"]["employee_no"] == "900001"
    assert not run["review"] and run["stats"]["employees_matched"] == 2
    approve(api, run)
    items = api.c.get("/api/employee-mappings").json()["items"]
    assert len(items) == 1 and items[0]["uses"] == 1

    # next month: new files, nothing to confirm again
    roster2 = build_roster(tmp_path / "feb.xlsx", {"VIG  TEST": expand("1S*28")}, month=2, sheet_name="Feb")
    template2 = build_template(tmp_path / "RD2.xlsx", [("900001", "Vig Test Rajan"), ("900002", "Vig Test Ellan")])
    api.upload(roster2, template2)
    run2 = autorun(api)
    assert run2["plan"]["matching"]["matches"][0]["status"] == "saved" and run2["can_approve"]

    # the saved employee is missing from a workbook -> the saved match is not applied (no guessing)
    template3 = build_template(tmp_path / "RD3.xlsx", [("900002", "Vig Test Ellan")])
    api.upload(roster2, template3)
    assert autorun(api)["plan"]["matching"]["matches"][0]["status"] != "saved"

    # edit + delete
    mid = items[0]["id"]
    r = api.c.put(f"/api/employee-mappings/{mid}", json={"employee_no": "900002", "employee_name": "Vig Test Ellan"})
    assert r.status_code == 200 and r.json()["employee_no"] == "900002"
    api.upload(roster2, template3)
    assert autorun(api)["plan"]["matching"]["matches"][0]["matched"]["name"] == "Vig Test Ellan"
    assert api.c.delete(f"/api/employee-mappings/{mid}").json() == {"deleted": True}
    assert api.c.get("/api/employee-mappings").json()["items"] == []
    assert api.c.delete(f"/api/employee-mappings/{mid}").status_code == 404


def test_manual_match_is_remembered_after_successful_processing(api, tmp_path):
    roster = build_roster(tmp_path / "r.xlsx", {"Kiran": PATTERNS["alice"]})
    template = build_template(tmp_path / "RD.xlsx", [("300", "Kiran Testaraja Test")])
    api.upload(roster, template)
    run = autorun(api)
    assert run["review"] and run["review"][0]["status"] == "suggested"   # partial name: never auto-matched
    manual = {run["review"][0]["roster_key"]: run["review"][0]["candidates"][0]["employee_key"]}
    run = autorun(api, manual_matches=manual)
    approve(api, run, manual_matches=manual)
    saved = api.c.get("/api/employee-mappings").json()["items"]
    assert [(s["roster_name"], s["employee_name"]) for s in saved] == [("Kiran", "Kiran Testaraja Test")]


def test_history_records_filenames_and_counts(api, standard_files):
    roster, template = standard_files
    api.upload(roster, template)
    approve(api, autorun(api))
    h = api.c.get("/api/history").json()["items"][0]
    assert h["roster_filename"] == "roster.xlsx" and h["rosterdata_filename"] == "RosterData.xlsx"
    assert (h["employees_matched"], h["employees_updated"], h["employees_skipped"]) == (4, 4, 1)
    assert h["status"] == "Completed" and h["output_available"]


def test_unknown_code_is_flagged_not_invented(api, tmp_path):
    roster = build_roster(tmp_path / "r.xlsx", {"Erin Test": PATTERNS["erin"]})
    template = build_template(tmp_path / "RD.xlsx", [("1", "Erin Test")])
    api.upload(roster, template)
    run = autorun(api)
    xx = next(c for c in run["detection"]["codes"] if c["code"] == "XX")
    assert xx["type"] == "unknown" and xx["login"] is None
    assert next(s for s in run["steps"] if s["label"] == "Identify shift codes")["status"] == "warning"
