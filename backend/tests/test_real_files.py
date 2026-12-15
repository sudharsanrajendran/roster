"""Acceptance test on the real roster workbooks (skipped when they are not available).

The real workbooks and the expected results contain employee data, so none of it is kept in the
repository. Point the environment variables at local files:

    NOC_REAL_ROSTER=/path/roster.xlsx
    NOC_REAL_ROSTERDATA=/path/RosterData.xlsx
    NOC_REAL_EXPECTED=/path/real_expected.local.json   (default: tests/real_expected.local.json)
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from openpyxl import load_workbook

ROSTER = Path(os.environ.get("NOC_REAL_ROSTER", "real_roster_not_configured.xlsx"))
RDATA = Path(os.environ.get("NOC_REAL_ROSTERDATA", "real_rosterdata_not_configured.xlsx"))
EXPECTED_FILE = Path(os.environ.get("NOC_REAL_EXPECTED", Path(__file__).with_name("real_expected.local.json")))
pytestmark = pytest.mark.skipif(not (ROSTER.exists() and RDATA.exists() and EXPECTED_FILE.exists()),
                                reason="real workbooks / expected results not available")

LOCAL = json.loads(EXPECTED_FILE.read_text(encoding="utf-8")) if EXPECTED_FILE.exists() else {}
# employee no -> [(from, to, login, logout, nextday, weekly offs)]
EXPECTED = {k: [tuple(r) for r in v] for k, v in LOCAL.get("expected_rows", {}).items()}


def test_real_workbooks_end_to_end(api, tmp_path):
    api.upload(ROSTER, RDATA)
    a = api.analyze()
    assert a["ready"] and a["roster"]["employee_count"] == LOCAL["roster_employees"]
    assert a["rosterdata"]["employee_count"] == LOCAL["rosterdata_employees"]
    m = api.match()
    st = {x["roster_name"]: x["status"] for x in m["matches"]}
    assert all(st[n] == "not_found" for n in LOCAL["not_found"])
    assert {n for n, s in st.items() if s == "suggested"} == set(LOCAL["suggested"])
    manual = api.accept_suggestions()
    pv = api.preview(manual_matches=manual, allow_row_insertion=True)
    assert pv["plan"]["summary"]["matched"] == LOCAL["matched"] and pv["dry_run_validation"]["passed"]
    resp = api.process(preview=pv, manual_matches=manual, allow_row_insertion=True)
    body = resp.json()
    assert body["success"] and body["summary"]["total_records_processed"] == LOCAL["rows_written"]
    assert body["summary"]["validation_errors"] == 0 and body["summary"]["validation_warnings"] == 0
    out = tmp_path / "RosterData_updated.xlsx"
    out.write_bytes(api.c.get(f"/api/download/{body['file_id']}").content)

    ws = load_workbook(out)["Sheet0"]
    got: dict[str, list] = {}
    for r in range(3, ws.max_row + 1):
        no = str(ws.cell(r, 1).value).strip()
        if ws.cell(r, 3).value:
            got.setdefault(no, []).append((
                ws.cell(r, 3).value, ws.cell(r, 4).value, ws.cell(r, 7).value, ws.cell(r, 8).value,
                ws.cell(r, 11).value, [v for v in (ws.cell(r, c).value for c in (12, 13, 14)) if v]))
            assert ws.cell(r, 9).value is None and ws.cell(r, 10).value is None      # section 20 A / B
    assert got == EXPECTED
    # everyone else: untouched
    orig = load_workbook(RDATA)["Sheet0"]
    originals = {str(orig.cell(r, 1).value).strip(): [orig.cell(r, c).value for c in range(1, 15)]
                 for r in range(3, orig.max_row + 1)}
    for r in range(3, ws.max_row + 1):
        no = str(ws.cell(r, 1).value).strip()
        if no not in EXPECTED:
            assert [ws.cell(r, c).value for c in range(1, 15)] == originals[no]
    assert ws.max_row == orig.max_row + LOCAL["rows_inserted"]
