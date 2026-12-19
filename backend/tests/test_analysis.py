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


def test_shift_change_creates_ranges():
    s = seg(PATTERNS["alice"])
    assert fmt(s) == [("2S", "01-03", "01-23", ["Friday", "Saturday"]), ("1S", "01-24", "01-31", ["Friday", "Saturday"])]
    assert [x.d.day for x in s.uncovered] == [1, 2]          # month-start weekly offs are left out


def test_weekly_off_pattern_change_splits_range():
    s = seg(PATTERNS["carol"])
    assert [(r[0], r[1], r[2]) for r in fmt(s)] == [("2S", "01-01", "01-04"), ("1S", "01-05", "01-23"), ("3S", "01-24", "01-31")]


def test_same_shift_stays_one_range_when_only_the_weekly_off_changes():
    # 1S with an extra Saturday off once and a worked Monday: still one 1S row; only shift changes add rows
    s = seg("3S*2 WO 1S*5 WO*3 1S*5 WO*2 1S*5 WO*2 2S*5 WO", start=date(2027, 1, 1))
    assert [r.shift for r in s.ranges] == ["3S", "1S", "2S"]
    one = s.ranges[1]
    assert one.weekly_off_names == ["Sunday", "Monday"]
    # the days that differ from the row are kept as reported exceptions, never hidden
    assert sorted(x.d.day for x in one.exceptions) == [4, 9]
    assert one.notes and "kept in one row" in one.notes[0] and s.issues


def test_leave_and_holiday_cut_the_row_unknown_codes_stay_inside():
    d = seg(PATTERNS["dave"])     # H WO 2S*5 WO*2 2S CL 2S*3 ...
    assert [(r[0], r[1], r[2]) for r in fmt(d)] == [("2S", "01-03", "01-10"), ("2S", "01-12", "01-31")]
    assert {(x.d.day, x.kind) for x in d.uncovered} == {(1, "holiday"), (2, "weekly_off"), (11, "leave")}
    for code in ("SL", "CL", "PL", "CO", "H", "HL"):
        # SL on 04/01: the row ends on 03/01 and the next row starts on 05/01
        r = seg(f"2S*3 {code} 2S*3")
        assert [(x[1], x[2]) for x in fmt(r)] == [("01-01", "01-03"), ("01-05", "01-07")], code
    w = seg("2S*3 WO 2S*3")       # a weekly off does not cut the row
    assert [(x[1], x[2]) for x in fmt(w)] == [("01-01", "01-07")]
    e = seg(PATTERNS["erin"])
    assert len(e.ranges) == 1 and any(x.code == "XX" for x in e.ranges[0].exceptions)


def test_a_shift_change_always_starts_a_new_row():
    s = seg("WO*2 2S*5 WO*2 3S*5 WO*2 2S*5 WO*2 2S*5 WO*2 2S")
    assert [r.shift for r in s.ranges] == ["2S", "3S", "2S"]


def test_month_start_off_days_are_left_out_of_the_first_row():
    s = seg("WO*4 2S*5 WO*2 2S*5 WO*2 2S*5 WO*2 2S*5 WO*1")   # Fri Sat Sun Mon off, then Tue-Sat work
    first = s.ranges[0]
    assert first.start == date(2027, 1, 5) and first.weekly_off_names == ["Sunday", "Monday"]
    assert [x.d.day for x in s.uncovered][:4] == [1, 2, 3, 4]
    # later rows may still start on a weekly off (only the start of the month is trimmed)
    t = seg("WO 2S*5 SL WO 1S*5 WO*2 1S*5 WO*2 1S*5 WO*2 1S*2")
    assert [(r.shift, r.start.day) for r in t.ranges] == [("2S", 2), ("1S", 8)]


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
    assert rng(emps["Alice Archer"]) == [("2S", "01-03", "01-23", ["Friday", "Saturday"]),
                                         ("1S", "01-24", "01-31", ["Friday", "Saturday"])]
    assert len(emps["Bob Baker"]["ranges"]) == 1 and emps["Bob Baker"]["ranges"][0]["next_day_logout"] is True
    assert a["rosterdata"]["required_missing"] == [] and a["rosterdata"]["employee_count"] == 8
    assert any(i["level"] == "warning" for i in emps["Dave Dunn"]["issues"])   # holiday + leave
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


def test_single_working_day_gets_its_own_one_day_row():
    # Jan 2027 lines shaped like the team roster (fictional): a lone 3S on the 2nd between weekly offs
    s = seg("WO 3S WO WO 2S*5 WO WO 2S*5 WO WO 2S*5 WO WO HL 1S*5")
    assert [(r[0], r[1], r[2]) for r in fmt(s)] == [("3S", "01-02", "01-02"), ("2S", "01-05", "01-25"),
                                                    ("1S", "01-27", "01-31")]
    assert s.ranges[0].weekly_off == []
    assert {x.d.day for x in s.uncovered} >= {1, 3, 4}
    # a lone 2S on the 1st, then CO and weekly offs before 1S starts
    m = seg("2S CO WO WO 1S*5 WO WO 1S*5 WO WO 1S*5 WO WO 1S*6")
    assert [(r[0], r[1], r[2]) for r in fmt(m)][0] == ("2S", "01-01", "01-01")
    assert [r.shift for r in m.ranges] == ["2S", "1S"]
    # the same shift continuing after the weekly offs is not a single day: it stays in one row
    p = seg("WO 2S WO WO 2S*5 WO WO 2S*5 WO WO 2S*5 WO WO 2S*6")
    assert [r.shift for r in p.ranges] == ["2S"] and p.ranges[0].start <= date(2027, 1, 2)
