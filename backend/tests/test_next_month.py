"""Create next month's shift roster: weekly rotation, weekly offs kept, one file per team roster."""
from __future__ import annotations

import io

import pytest
from datetime import date

from openpyxl import load_workbook

from app.services.next_month import plan_employee
from app.services.shift_mapping import DEFAULT_CODES, ShiftMap
from make_fixtures import build_roster, expand
from test_universal import build_aws_like

SM = ShiftMap([dict(c) for c in DEFAULT_CODES])
JAN = [date(2027, 1, i + 1) for i in range(31)]          # 01/01/2027 is a Friday
FEB = [date(2027, 2, i + 1) for i in range(28)]          # 01/02/2027 is a Monday
CYCLE = ["1S", "2S", "3S"]


def plan(spec, new=FEB):
    return plan_employee(JAN, expand(spec), SM, CYCLE, new)


def test_rotation_continues_the_week_then_moves_to_the_next_shift_every_week():
    codes, how = plan("WO*2 2S*5 WO*2 2S*5 WO*2 2S*5 WO*2 1S*5 WO*2 1S")      # last work day Sun 31/01 = 1S
    assert how == "rotated"
    # Mon 01/02 - Sat 06/02 is the same week as Sun 31/01: still 1S; Fri/Sat stay weekly offs
    assert codes[:6] == ["1S", "1S", "1S", "1S", "WO", "WO"]
    assert codes[6:13] == ["2S"] * 5 + ["WO", "WO"]         # week of Sun 07/02
    assert codes[13:20] == ["3S"] * 5 + ["WO", "WO"]        # week of Sun 14/02
    assert codes[20:27] == ["1S"] * 5 + ["WO", "WO"]        # back to 1S
    assert codes[27] == "2S"


def test_leave_is_not_carried_over_and_a_fixed_shift_stays():
    codes, how = plan("2S*3 CL 2S*3 SL 2S*10 HL 2S*12")
    assert how == "fixed" and codes == ["2S"] * 28
    codes, how = plan("WO 3S WO WO 2S*5 WO WO 2S*5 WO WO 2S*5 WO WO HL 1S*5")
    assert how == "rotated" and "HL" not in codes
    assert codes[0] == "WO" and codes[1] == "1S"            # Monday stays a weekly off; same week -> 1S


def test_someone_without_working_days_only_keeps_weekly_offs():
    codes, how = plan("PL*31")
    assert how == "offs_only" and codes == [None] * 28


_OFF = pytest.mark.skip(reason="next-month roster route is switched off for now")


def _make(api, paths):
    ids = []
    for p in paths:
        r = api.c.post("/api/upload/shift-roster", files={"file": (p.name, p.read_bytes())})
        assert r.status_code == 200, r.text
        ids.append(r.json()["file_id"])
    r = api.c.post("/api/next-month-roster", json={"roster_file_ids": ids})
    assert r.status_code == 200, r.text
    return r.json()["files"]


def _download(api, f):
    r = api.c.get(f"/api/download/{f['file_id']}")
    assert r.status_code == 200
    assert f["filename"].replace(" ", "%20") in r.headers["content-disposition"]
    return load_workbook(io.BytesIO(r.content))


@_OFF
def test_two_team_rosters_give_two_separate_files_in_the_same_layout(api, tmp_path):
    aws = build_aws_like(tmp_path / "AWS_shift Roster.xlsx", [
        ("CASH AWS", "Sathish Test", 9000000001, "HL WO WO PL 2S*3 PL WO WO 2S*5 WO WO 2S*5 WO WO 2S HL 2S*3 WO WO"),
        ("AWS", "Pavan Test", 9000000002, "WO 2S WO WO 2S*5 WO WO 2S*5 WO WO 2S*5 WO WO 2S*6"),
        ("CASH", "Vignesh Test", 9000000003, "HL WO WO 1S*5 WO WO 1S*3 CL PL WO WO PL 1S*4 WO WO NX*4 CO WO WO")])
    noc = build_roster(tmp_path / "NOC_Jan_Roster.xlsx", {"Alice Archer": "WO*2 2S*5 WO*2 2S*5 WO*2 2S*5 WO*2 1S*5 WO*2 1S"})
    files = _make(api, [aws, noc])
    assert [f["source_filename"] for f in files] == ["AWS_shift Roster.xlsx", "NOC_Jan_Roster.xlsx"]
    assert [f["filename"] for f in files] == ["AWS_shift Roster_FEB_2027.xlsx", "NOC_Feb_Roster_2027.xlsx"]
    assert all(f["month"] == "February 2027" for f in files)

    ws = _download(api, files[0])["Sheet1"]
    assert ws["D1"].value == "FEB : 2027"
    assert [ws.cell(2, 4 + i).value for i in range(7)] == ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
    assert [ws.cell(3, 4 + i).value for i in range(28)] == list(range(1, 29))
    assert all(ws.column_dimensions[c].hidden for c in ("AF", "AG", "AH"))      # 29-31 do not exist in Feb
    assert [ws.cell(r, 2).value for r in (4, 5, 6)] == ["Sathish Test", "Pavan Test", "Vignesh Test"]
    assert ws.cell(4, 1).value == "CASH AWS" and ws.cell(4, 3).value == 9000000001   # other columns kept
    row = lambda r: [ws.cell(r, 4 + i).value for i in range(28)]   # noqa: E731
    assert set(row(5)) <= {"2S", "WO"}                               # Pavan: one shift all month -> stays 2S
    v = row(6)          # Vignesh: last NX week ended 28/01, so 01/02 starts a new week -> 1S, then 2S, NX
    assert v[0] == "1S" and v[6] == "WO" and v[7] == "2S" and v[14] == "NX" and "CL" not in v and "PL" not in v
    # legend head counts recounted for February
    counts = {ws.cell(r, 1).value[:12]: [ws.cell(r, 4 + i).value for i in range(28)] for r in (7, 8, 9)}
    assert counts["First Shift("][6] == sum(1 for r in (4, 5, 6) if ws.cell(r, 4 + 6).value == "1S")
    assert counts["Night Shift("][14] == 1 and counts["Night Shift("][0] == 0

    wb2 = _download(api, files[1])
    assert wb2.sheetnames == ["Feb"]                                  # month sheet renamed
    assert [c.value for c in wb2["Feb"][4][1:3]] == ["1S", "1S"]


@_OFF
def test_february_to_march_adds_the_extra_day_columns(api, tmp_path):
    feb = build_roster(tmp_path / "Feb.xlsx", {"Kavi Test": "2S*28"}, month=2, year=2027, sheet_name="Feb")
    f = _make(api, [feb])[0]
    assert f["month"] == "March 2027"
    ws = _download(api, f)["Mar"]
    assert [ws.cell(3, 2 + i).value for i in range(31)] == list(range(1, 32))
    assert [ws.cell(4, 2 + i).value for i in range(31)] == ["2S"] * 31
    assert ws.cell(4, 32).fill.fgColor.rgb == ws.cell(4, 29).fill.fgColor.rgb   # styled like the others
    assert ws.cell(4, 32).border.left.style == ws.cell(4, 29).border.left.style


@_OFF
def test_december_rolls_over_to_january_of_next_year(api, tmp_path):
    dec = build_roster(tmp_path / "Dec.xlsx", {"Kavi Test": "1S*5 WO*2 " * 4 + "1S*3"}, month=12, year=2027,
                       sheet_name="Dec")
    f = _make(api, [dec])[0]
    assert f["month"] == "January 2028" and f["filename"] == "Jan_2028.xlsx"
