"""Excel analysis engine: dynamic layout detection, date ranges, matching."""
from __future__ import annotations

from datetime import date

import pytest
from openpyxl import load_workbook

from app.services.matcher import IGNORE, match_employees
from app.services.roster_parser import parse_roster
from app.services.segmenter import build_days, segment
from app.services.shift_mapping import ShiftMap, DEFAULT_CODES
from make_fixtures import PATTERNS, build_roster, build_template, expand

SM = ShiftMap([dict(c) for c in DEFAULT_CODES])


def rng(emp):
    return [(r["shift"], r["start"][5:], r["end"][5:], r["weekly_off"]) for r in emp["ranges"]]


# ------------------------------------------------------------------------------------ layouts
def test_classic_layout_detected(tmp_path):
    p = build_roster(tmp_path / "r.xlsx", {"A One": PATTERNS["alice"]})
    sp = parse_roster(p)[0]
    assert sp.detected and not sp.needs_mapping and sp.confidence >= 0.8
    assert sp.mapping["header_row"] == 3 and sp.mapping["name_col"] == 1
    assert (sp.mapping["first_date_col"], sp.mapping["last_date_col"]) == (2, 32)
    assert (sp.mapping["month"], sp.mapping["year"]) == (1, 2027)
    assert sp.dates[0] == date(2027, 1, 1) and sp.dates[-1] == date(2027, 1, 31)
    assert [e["name"] for e in sp.employees] == ["A One"]


def test_shifted_layout_with_real_dates_and_extra_columns(tmp_path):
    """Different header row, name column, real date cells, no title: nothing may be hard coded."""
    p = build_roster(tmp_path / "r.xlsx", {"Bee Two": PATTERNS["bob"], "Cee Three": PATTERNS["alice"]},
                     layout="shifted", month=3, year=2027, sheet_name="Roster")
    sp = parse_roster(p)[0]
    assert sp.detected and not sp.needs_mapping
    assert sp.mapping["header_row"] == 8 and sp.mapping["name_col"] == 3 and sp.mapping["first_date_col"] == 5
    assert sp.dates[0] == date(2027, 3, 1)
    assert [e["name"] for e in sp.employees] == ["Bee Two", "Cee Three"]


def test_month_from_sheet_name_and_year_from_weekday_row(tmp_path):
    codes = ["1S"] * 28          # February 2027 has 28 days; Feb 1 2027 is a Monday
    p = build_roster(tmp_path / "r.xlsx", {"Dee Four": codes}, layout="monthname", month=2, year=2027, sheet_name="Feb")
    sp = parse_roster(p)[0]
    assert sp.detected and sp.mapping["month"] == 2 and sp.mapping["year"] == 2027
    assert len(sp.dates) == 28
    assert any("inferred" in n for n in sp.notes)


def test_non_roster_sheet_is_not_treated_as_roster(tmp_path):
    p = build_roster(tmp_path / "r.xlsx", {"A One": PATTERNS["alice"]}, extra_noise_sheet=True)
    sheets = {s.sheet: s for s in parse_roster(p)}
    assert sheets["Jan"].detected and not sheets["Legend"].detected


def test_weekday_mismatch_requires_mapping_then_override_fixes(tmp_path):
    p = build_roster(tmp_path / "r.xlsx", {"A One": PATTERNS["alice"]})
    wb = load_workbook(p)
    wb["Jan"]["B1"] = "March 2027"            # wrong month: weekdays no longer fit
    wb.save(p)
    sp = parse_roster(p)[0]
    # the title (March) disagrees with the sheet name (Jan) and with the weekday row -> confirmation needed
    assert sp.needs_mapping and any("do not match the calendar" in i["message"] or "Conflicting month/year"
                                    in i["message"] for i in sp.issues)
    fixed = parse_roster(p, {"Jan": {"month": 1, "year": 2027}})[0]
    assert not fixed.needs_mapping and fixed.dates[0] == date(2027, 1, 1)


def test_missing_month_asks_for_mapping(tmp_path):
    p = build_roster(tmp_path / "r.xlsx", {"A One": PATTERNS["alice"]}, sheet_name="Sheet1")
    wb = load_workbook(p)
    wb["Sheet1"]["B1"] = None
    wb["Sheet1"].unmerge_cells("B1:AF1")
    for c in wb["Sheet1"][2]:
        if isinstance(c.value, str) and c.value in ("FRI", "SAT", "SUN", "MON", "TUE", "WED", "THU"):
            c.value = None                    # no weekday row either -> nothing to infer from
    wb.save(p)
    sp = parse_roster(p)[0]
    assert sp.needs_mapping and any("Month / year" in i["message"] for i in sp.issues)
    ok = parse_roster(p, {"Sheet1": {"month": 1, "year": 2027}})[0]
    assert ok.detected and not ok.needs_mapping


def test_manual_column_mapping_override(tmp_path):
    p = build_roster(tmp_path / "r.xlsx", {"A One": PATTERNS["alice"], "B Two": PATTERNS["bob"]})
    sp = parse_roster(p, {"Jan": {"header_row": 3, "name_col": 1, "first_date_col": 2, "last_date_col": 16}})[0]
    assert len(sp.dates) == 15 and sp.dates[-1] == date(2027, 1, 15) and sp.employees[0]["codes"][-1] == "WO"


def test_day_numbers_wrapping_across_months(tmp_path):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Cycle"
    ws["A1"] = "Roster cycle January 2027"
    days = list(range(26, 32)) + list(range(1, 26))
    for i, d in enumerate(days):
        ws.cell(3, 2 + i, d)
    ws["A4"] = "Wrap Person"
    for i in range(len(days)):
        ws.cell(4, 2 + i, "2S")
    p = tmp_path / "wrap.xlsx"
    wb.save(p)
    sp = parse_roster(p)[0]
    assert sp.dates[0] == date(2027, 1, 26) and sp.dates[6] == date(2027, 2, 1) and sp.dates[-1] == date(2027, 2, 25)


# ------------------------------------------------------------------------------------ segmentation
def seg(spec: str, start=date(2027, 1, 1), sm=SM):
    codes = expand(spec)
    dates = [date.fromordinal(start.toordinal() + i) for i in range(len(codes))]
    return segment(build_days(dates, codes, sm))


def fmt(s):
    return [(r.shift, r.start.strftime("%m-%d"), r.end.strftime("%m-%d"), r.weekly_off_names) for r in s.ranges]


def test_every_working_block_is_its_own_row():
    # Jan 1 2027 is a Friday: WO Fri/Sat, 2S Sun-Thu ...; every WO run cuts the row
    s = seg(PATTERNS["alice"])
    assert fmt(s) == [("2S", "01-03", "01-07", []), ("2S", "01-10", "01-14", []), ("2S", "01-17", "01-21", []),
                      ("1S", "01-24", "01-28", []), ("1S", "01-31", "01-31", [])]
    assert all(x.kind == "weekly_off" for x in s.uncovered)


def test_shift_change_without_off_day_starts_a_new_row():
    s = seg(PATTERNS["carol"])
    assert [(r[0], r[1], r[2]) for r in fmt(s)][:2] == [("2S", "01-01", "01-02"), ("1S", "01-05", "01-07")]
    s = seg("2S*3 3S*2 2S*2")
    assert [(r[0], r[1], r[2]) for r in fmt(s)] == [("2S", "01-01", "01-03"), ("3S", "01-04", "01-05"),
                                                    ("2S", "01-06", "01-07")]


def test_leave_holiday_comp_off_and_unknown_codes_cut_the_row():
    d = seg(PATTERNS["dave"])     # H WO 2S*5 WO*2 2S CL 2S*3 ...
    assert [(r[1], r[2]) for r in fmt(d)][:3] == [("01-03", "01-07"), ("01-10", "01-10"), ("01-12", "01-14")]
    assert {(x.d.day, x.kind) for x in d.uncovered} >= {(1, "holiday"), (11, "leave")}
    e = seg(PATTERNS["erin"])     # ... 2S*2 XX 2S*2 ...
    assert [(r[1], r[2]) for r in fmt(e)][1:3] == [("01-10", "01-11"), ("01-13", "01-14")]
    assert any(x.code == "XX" for x in e.uncovered)
    for code in ("PL", "CL", "CO", "HL", "H", "WO"):
        r = seg(f"2S*2 {code} 2S*2")
        assert [(x[1], x[2]) for x in fmt(r)] == [("01-01", "01-02"), ("01-04", "01-05")], code


def test_single_day_shift_gets_its_own_row():
    # like a roster line "WO 3S WO WO 2S*5": the lone 3S day is one row, then 2S continues in a new row
    s = seg("WO 3S WO*2 2S*5 WO*2")
    assert fmt(s) == [("3S", "01-02", "01-02", []), ("2S", "01-05", "01-09", [])]


def test_weekly_offs_are_not_reported_as_issues():
    from app.services.segmenter import describe_uncovered
    s = seg("WO*2 2S*5 WO*2 2S CL 2S")
    msgs = [i["message"] for i in describe_uncovered(s.uncovered)]
    assert len(msgs) == 1 and "CL" in msgs[0]


def test_gap_in_dates_breaks_ranges():
    codes = ["2S", "2S", "2S", "2S"]
    dates = [date(2027, 1, 1), date(2027, 1, 2), date(2027, 1, 5), date(2027, 1, 6)]
    s = segment(build_days(dates, codes, SM))
    assert len(s.ranges) == 2


def test_unmapped_shift_code_is_shift_without_times():
    sm = ShiftMap([c for c in DEFAULT_CODES if c["code"] != "3S"])
    assert sm.classify("3S") == "shift" and sm.times("3S") is None and sm.classify("QQ") == "unknown"


# ------------------------------------------------------------------------------------ matching
RD = [
    {"key": "101", "employee_no": "101", "name": "Alice Archer", "rows": [{"row": 3}]},
    {"key": "102", "employee_no": "102", "name": "Kiran Testaraja", "rows": [{"row": 4}]},
    {"key": "103", "employee_no": "103", "name": "John Smith", "rows": [{"row": 5}]},
    {"key": "104", "employee_no": "104", "name": "Jon Smith", "rows": [{"row": 6}]},
    {"key": "105", "employee_no": "105", "name": "Twin Name", "rows": [{"row": 7}]},
    {"key": "106", "employee_no": "106", "name": "TWIN  name", "rows": [{"row": 8}]},
    {"key": "107", "employee_no": "107", "name": "Amelina Fortnan", "rows": [{"row": 9}]},
]


def m(*names, manual=None, dup=()):
    emps = [{"key": n.lower(), "name": n, "duplicate": n in dup} for n in names]
    return {x["roster_name"]: x for x in match_employees(emps, RD, manual)["matches"]}


def test_exact_match_ignores_case_and_spaces():
    r = m("  alice   ARCHER ")
    assert r["  alice   ARCHER "]["status"] == "matched"


def test_partial_and_fuzzy_names_are_only_suggestions():
    r = m("Kiran", "Amelina Fortnah")
    assert r["Kiran"]["status"] == "suggested" and r["Kiran"]["matched"] is None
    assert r["Amelina Fortnah"]["status"] == "suggested"
    assert r["Amelina Fortnah"]["candidates"][0]["name"] == "Amelina Fortnan"


def test_ambiguous_names_are_never_auto_matched():
    r = m("Twin Name", "John Smyth")
    assert r["Twin Name"]["status"] == "ambiguous" and r["Twin Name"]["matched"] is None
    assert r["John Smyth"]["status"] == "ambiguous" and len(r["John Smyth"]["candidates"]) == 2


def test_duplicate_name_in_roster_requires_manual_match():
    r = m("Alice Archer", dup=("Alice Archer",))
    assert r["Alice Archer"]["status"] == "ambiguous"


def test_not_found():
    assert m("Nobody Here")["Nobody Here"]["status"] == "not_found"


def test_manual_match_and_ignore():
    r = m("Nobody Here", "Alice Archer", manual={"nobody here": "103", "alice archer": IGNORE})
    assert r["Nobody Here"]["status"] == "manual" and r["Nobody Here"]["matched"]["employee_no"] == "103"
    assert r["Alice Archer"]["status"] == "ignored"


def test_two_roster_names_cannot_claim_same_employee():
    r = m("Alice Archer", "Nobody", manual={"nobody": "101"})
    assert r["Alice Archer"]["status"] == "ambiguous" and r["Nobody"]["status"] == "ambiguous"


# ------------------------------------------------------------------------------------ API level
def test_api_analysis_of_standard_files(api, standard_files):
    api.upload(*standard_files)
    a = api.analyze()
    assert a["ready"] and not a["blockers"]
    emps = {e["name"]: e for e in a["roster"]["employees"]}
    assert rng(emps["Alice Archer"])[0] == ("2S", "01-03", "01-07", [])
    assert [r["shift"] for r in emps["Alice Archer"]["ranges"]] == ["2S"] * 3 + ["1S"] * 2
    assert len(emps["Bob Baker"]["ranges"]) == 1 and emps["Bob Baker"]["ranges"][0]["next_day_logout"] is True
    assert a["rosterdata"]["required_missing"] == [] and a["rosterdata"]["employee_count"] == 8
    assert any("CL" in i["message"] for i in emps["Dave Dunn"]["issues"])     # skipped leave is listed
    m_ = api.match()
    st = {x["roster_name"]: x["status"] for x in m_["matches"]}
    assert st == {"Alice Archer": "matched", "Bob Baker": "matched", "Carol Clark": "matched",
                  "Dave Dunn": "matched", "Zed Zebra": "not_found"}


def test_api_rosterdata_headers_found_at_other_positions(api, tmp_path):
    roster = build_roster(tmp_path / "r.xlsx", {"Alice Archer": PATTERNS["alice"]})
    tpl = build_template(tmp_path / "t.xlsx", [("1", "Alice Archer")], header_row=5)
    api.upload(roster, tpl)
    a = api.analyze()
    assert a["rosterdata"]["header_row"] == 5 and a["rosterdata"]["first_data_row"] == 6
    assert a["rosterdata"]["columns"]["from_date"]["letter"] == "C"


def test_api_requires_mapping_when_headers_unrecognised(api, tmp_path):
    from openpyxl import Workbook
    roster = build_roster(tmp_path / "r.xlsx", {"Alice Archer": PATTERNS["alice"]})
    wb = Workbook()
    ws = wb.active
    ws.append(["Col A", "Col B", "Col C"])
    ws.append(["1", "Alice Archer", "x"])
    p = tmp_path / "unknown.xlsx"
    wb.save(p)
    api.upload(roster, p)
    a = api.analyze()
    assert not a["ready"] and a["rosterdata"]["needs_mapping"]
    # explicit mapping resolves it
    cols = {"employee_no": 1, "employee_name": 2, "from_date": 3, "to_date": 3}
    a2 = api.analyze(rosterdata_mapping={"sheet": "Sheet", "header_row": 1, "columns": cols})
    assert not a2["rosterdata"]["needs_mapping"]
