"""Several team rosters (different layouts) combined into one RosterData / route-matrix template.

All workbooks are generated here with obviously fictional names and ids.
January 2027 starts on a Friday.
"""
from __future__ import annotations

import calendar
import io
from datetime import date, datetime

from openpyxl import Workbook, load_workbook

from make_fixtures import PATTERNS, build_roster, build_template, expand

YEAR, MONTH, ND = 2027, 1, 31
FIRST_HALF = expand("WO WO 2S*5 WO WO 2S*5 WO")                       # 1-15 Jan
SECOND_HALF = expand("WO ZX*5 WO WO ZX*5 WO WO ZX")                     # 16-31 Jan
NIGHTS = expand("WO*2 NX*5 WO*2 NX*5 WO*2 NX*5 WO*2 NX*5 WO*2 NX")


def _days(codes_or_spec):
    codes = expand(codes_or_spec) if isinstance(codes_or_spec, str) else list(codes_or_spec)
    assert len(codes) == ND, len(codes)
    return codes


def build_aws_team(path, people):
    """Team column, name under 'Employee Details', 'JAN : 2027' title, legend rows at the bottom."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws["A1"], ws["B1"] = "Team", "Employee Details"
    ws.cell(1, 4, f"{calendar.month_abbr[MONTH].upper()} : {YEAR}")
    ws.merge_cells(start_row=1, start_column=4, end_row=1, end_column=3 + ND)
    for i in range(ND):
        ws.cell(2, 4 + i, date(YEAR, MONTH, i + 1).strftime("%a").upper())
        ws.cell(3, 4 + i, i + 1)
    r = 4
    for name, codes in people:
        ws.cell(r, 1, "CLOUD OPS")
        ws.cell(r, 2, name)
        ws.cell(r, 3, 9000000000 + r)                      # fictional phone number - must never be read
        for i, code in enumerate(_days(codes)):
            ws.cell(r, 4 + i, code)
        r += 1
    for text in ("Second Shift(2S) 01:30 PM to 10:30 PM (IST)", "Night Shift(NX) 10:00 PM to 07:00 AM (IST)"):
        ws.cell(r, 1, text)
        r += 1
    wb.save(path)
    return path


def build_id_team(path, title, people, legend):
    """Employee-ID column B, 'Associate Name' in column E, real dates from column H, legend at the bottom."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Schedule"
    ws["A1"] = title
    ws["A2"] = f"Roster for {calendar.month_name[MONTH]} {YEAR}"
    hdr = 5
    for col, text in {1: "S.No", 2: "Emp ID", 3: "Department", 5: "Associate Name"}.items():
        ws.cell(hdr, col, text)
    for i in range(ND):
        ws.cell(hdr - 1, 8 + i, date(YEAR, MONTH, i + 1).strftime("%A"))
        ws.cell(hdr, 8 + i, datetime(YEAR, MONTH, i + 1))
    r = hdr + 1
    for n, (eid, name, codes) in enumerate(people):
        ws.cell(r, 1, n + 1)
        ws.cell(r, 2, eid)
        ws.cell(r, 3, "Security")
        ws.cell(r, 5, name)
        for i, code in enumerate(_days(codes)):
            ws.cell(r, 8 + i, code)
        r += 1
    r += 1
    for text in legend:
        ws.cell(r, 1, text)
        r += 1
    wb.save(path)
    return path


def upload_many(api, rosters, template):
    ids = []
    for p in rosters:
        r = api.c.post("/api/upload/shift-roster", files={"file": (p.name, p.read_bytes())})
        assert r.status_code == 200, r.text
        ids.append(r.json()["file_id"])
    r = api.c.post("/api/upload/roster-data", files={"file": (template.name, template.read_bytes())})
    assert r.status_code == 200, r.text
    api.rid, api.did = ids[0], r.json()["file_id"]
    api.ids = ids
    return {"roster_file_id": ids[0], "roster_file_ids": ids, "roster_data_file_id": api.did}


def autorun(api, body, **extra):
    r = api.c.post("/api/auto-run", json={**body, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def approve(api, body, run, **extra):
    r = api.c.post("/api/process", json={**body, **extra, "approved": True, "selected_keys": None,
                                         "allow_row_insertion": run["allow_row_insertion"],
                                         "plan_hash": run["plan"]["plan_hash"]})
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["success"], res
    return res


def rows_of(ws, name):
    return [r for r in range(3, ws.max_row + 1) if ws.cell(r, 2).value == name]


def three_teams(tmp_path):
    noc = build_roster(tmp_path / "NOC_Roster.xlsx", {
        "Alice Archer": PATTERNS["alice"], "Bob Baker": PATTERNS["bob"], "Hal Hart": PATTERNS["alice"]})
    aws = build_aws_team(tmp_path / "AWS_Roster.xlsx", [
        ("Carol Clark", NIGHTS),
        ("Gina Gray", FIRST_HALF + [None] * 16),           # moved to the Zscaler team on 16 Jan
        ("Hal Hart", PATTERNS["bob"]),                      # contradicts the NOC roster -> must not be written
    ])
    zs = build_id_team(tmp_path / "Zscaler_Roster.xlsx", "Zscaler Team", [
        ("Z300", "Dave Dunn", NIGHTS),
        ("Z301", "Gina Gray", [None] * 15 + SECOND_HALF),
    ], ["NX - 21:00 to 06:00", "ZX - 14:00 to 23:00"])
    template = build_template(tmp_path / "Route_Matrix.xlsx", [
        ("101", "Alice Archer"), ("102", "Bob Baker"), ("103", "Carol Clark"), ("Z300", "Dave Dunn"),
        ("Z301", "Gina Gray"), ("105", "Hal Hart"), ("106", "Unrelated Person")])
    return [noc, aws, zs], template


def test_three_team_rosters_fill_one_template(api, tmp_path):
    rosters, template = three_teams(tmp_path)
    body = upload_many(api, rosters, template)
    run = autorun(api, body)

    files = run["detection"]["roster"]["files"]
    assert [f["team"] for f in files] == ["NOC Roster", "AWS Roster", "Zscaler Roster"]
    assert run["stats"]["roster_files"] == 3
    assert run["stats"]["employees_detected"] == 6          # Gina and Hal are combined across teams
    assert run["stats"]["multi_team_employees"] == 2
    sheets = {s["team"]: s for s in run["detection"]["roster"]["sheets"] if s["used"]}
    assert sheets["AWS Roster"]["name_column"] == "B" and sheets["Zscaler Roster"]["name_column"] == "E"
    assert sheets["Zscaler Roster"]["id_column"] == "B"

    # each team's own legend: the same code NX means different times in AWS and Zscaler
    codes = {(c["team"], c["code"]): c for c in run["detection"]["codes"]}
    assert (codes[("AWS Roster", "NX")]["login"], codes[("AWS Roster", "NX")]["logout"]) == ("22:00", "07:00")
    assert (codes[("Zscaler Roster", "NX")]["login"], codes[("Zscaler Roster", "NX")]["logout"]) == ("21:00", "06:00")

    m = {x["roster_name"]: x for x in run["plan"]["matching"]["matches"]}
    assert m["Alice Archer"]["status"] == "matched" and m["Carol Clark"]["status"] == "matched"
    assert m["Dave Dunn"]["message"] == "Employee ID match"
    # in two team rosters -> never matched automatically, even though Zscaler carries an id for Gina
    assert m["Gina Gray"]["status"] == "suggested" and "confirm" in m["Gina Gray"]["message"]
    assert m["Hal Hart"]["status"] == "suggested"
    assert {r["roster_name"] for r in run["review"]} == {"Gina Gray", "Hal Hart"}

    # the user confirms both; Hal's rosters contradict each other, so he stays blocked
    manual = {m["Gina Gray"]["roster_key"]: m["Gina Gray"]["candidates"][0]["employee_key"],
              m["Hal Hart"]["roster_key"]: m["Hal Hart"]["candidates"][0]["employee_key"]}
    run = autorun(api, body, manual_matches=manual)
    emp = {e["roster_name"]: e for e in run["plan"]["employees"]}
    assert emp["Hal Hart"]["status"] == "blocked"
    assert any("NOC Roster and AWS Roster files give different shifts" in b for b in emp["Hal Hart"]["blockers"])
    gina = [r for r in run["plan"]["rows"] if r["roster_name"] == "Gina Gray"]
    # AWS gives 1-15 Jan, Zscaler 16-31 Jan; one row per block of working days, WO days are cut out
    assert [(g["new_shift"], g["start_date"][8:], g["end_date"][8:], g["weekly_off"]) for g in gina] == [
        ("2S", "03", "07", []), ("2S", "10", "14", []),
        ("ZX", "17", "21", []), ("ZX", "24", "28", []), ("ZX", "31", "31", [])]
    assert run["can_approve"] and run["dry_run_validation"]["passed"], run["dry_run_validation"]

    res = approve(api, body, run, manual_matches=manual)
    assert res["summary"]["employees_updated"] == 5
    r = api.c.get(f"/api/download/{res['file_id']}")
    assert r.status_code == 200
    ws = load_workbook(io.BytesIO(r.content))["Sheet0"]

    for name in ("Alice Archer", "Bob Baker", "Carol Clark", "Dave Dunn", "Gina Gray", "Hal Hart",
                 "Unrelated Person"):
        assert rows_of(ws, name), name
    carol, dave, gina = rows_of(ws, "Carol Clark"), rows_of(ws, "Dave Dunn"), rows_of(ws, "Gina Gray")
    assert {(ws.cell(x, 7).value, ws.cell(x, 8).value, ws.cell(x, 11).value) for x in carol} == {("22:00", "07:00", "Y")}
    assert {(ws.cell(x, 7).value, ws.cell(x, 8).value, ws.cell(x, 11).value) for x in dave} == {("21:00", "06:00", "Y")}
    assert [(ws.cell(x, 7).value, ws.cell(x, 8).value, ws.cell(x, 11).value) for x in gina] == [
        ("13:30", "22:30", None)] * 2 + [("14:00", "23:00", None)] * 3
    hal = rows_of(ws, "Hal Hart")
    assert len(hal) == 1 and all(ws.cell(hal[0], c).value is None for c in (3, 4, 7, 8))      # untouched
    other = rows_of(ws, "Unrelated Person")
    assert len(other) == 1 and ws.cell(other[0], 3).value is None

    hist = api.c.get("/api/history").json()
    items = hist if isinstance(hist, list) else hist.get("items", hist.get("records", []))
    assert "NOC_Roster.xlsx" in items[0]["roster_filename"] and "Zscaler_Roster.xlsx" in items[0]["roster_filename"]


def test_same_name_with_different_ids_in_two_teams_is_never_mixed(api, tmp_path):
    a = build_id_team(tmp_path / "Team_A.xlsx", "Team A", [("T100", "Ivy Ito", NIGHTS)],
                      ["NX - 21:00 to 06:00"])
    b = build_id_team(tmp_path / "Team_B.xlsx", "Team B", [("T200", "Ivy Ito", FIRST_HALF + SECOND_HALF)],
                      ["2S - 13:30 to 22:30", "ZX - 14:00 to 23:00"])
    template = build_template(tmp_path / "RD.xlsx", [("T100", "Ivy Ito"), ("T200", "Ivy Ito")])
    body = upload_many(api, [a, b], template)
    run = autorun(api, body)
    assert run["stats"]["employees_detected"] == 2                 # two people, not one combined person
    matches = run["plan"]["matching"]["matches"]
    assert sorted(m["matched"]["employee_no"] for m in matches) == ["T100", "T200"]   # each by their own id
    assert all(m["message"] == "Employee ID match" for m in matches)
    res = approve(api, body, run)
    ws = load_workbook(io.BytesIO(api.c.get(f"/api/download/{res['file_id']}").content))["Sheet0"]
    by_no: dict[str, set] = {}
    for x in range(3, ws.max_row + 1):
        if ws.cell(x, 2).value == "Ivy Ito":
            by_no.setdefault(str(ws.cell(x, 1).value), set()).add(ws.cell(x, 7).value)
    assert by_no["T100"] == {"21:00"} and by_no["T200"] == {"13:30", "14:00"}


def test_identical_roster_uploaded_twice_is_ignored(api, tmp_path):
    noc = build_roster(tmp_path / "NOC.xlsx", {"Alice Archer": PATTERNS["alice"]})
    copy = tmp_path / "NOC copy.xlsx"
    copy.write_bytes(noc.read_bytes())
    template = build_template(tmp_path / "RD.xlsx", [("101", "Alice Archer")])
    body = upload_many(api, [noc, copy], template)
    run = autorun(api, body)
    assert run["stats"]["employees_detected"] == 1 and run["stats"]["roster_files"] == 1
    assert any("identical" in i["message"] for i in run["issues"])
    m = run["plan"]["matching"]["matches"][0]
    assert m["status"] == "matched"                               # not treated as a two-team person
    approve(api, body, run)


def test_single_roster_requests_are_unchanged(api, standard_files):
    roster, template = standard_files
    api.upload(roster, template)
    run = autorun(api, {**api.body})
    assert "files" in run["detection"]["roster"] and run["stats"]["roster_files"] == 1
    assert all("team" not in c for c in run["detection"]["codes"])
    assert run["steps"][0]["label"] == "Read both workbooks"
