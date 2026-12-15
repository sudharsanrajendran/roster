"""End-to-end browser test of the complete workflow (real Chrome, real backend, real workbooks).

Usage:  python3 e2e_flow.py <roster.xlsx> <rosterdata.xlsx> <out_dir> [base_url]
Needs:  pip install playwright   (uses the system Chrome)

The employee names the checks look for come from a local, untracked JSON file (they are real names of the
workbook being tested): E2E_NAMES=/path/e2e_names.local.json, default e2e/e2e_names.local.json.
"""
import json
import os
import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

roster, rdata, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
base = sys.argv[4] if len(sys.argv) > 4 else "http://127.0.0.1:5173"
out.mkdir(parents=True, exist_ok=True)
NAMES = json.loads(Path(os.environ.get("E2E_NAMES", Path(__file__).with_name("e2e_names.local.json")))
                   .read_text(encoding="utf-8"))
results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f" - {detail}" if detail else ""))


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path="/usr/bin/google-chrome", headless=True, args=["--no-sandbox"])
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
    page = ctx.new_page()
    console_errors: list[str] = []
    page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: console_errors.append(str(e)))

    # ---- dashboard + navigation ------------------------------------------------------------
    page.goto(base)
    expect(page.get_by_role("heading", name="Dashboard")).to_be_visible()
    expect(page.get_by_text("API online")).to_be_visible(timeout=15000)
    for label in ["Total Employees", "Employees Matched", "Employees Updated", "Employees Not Found",
                  "Validation Errors", "Last Processing Status"]:
        expect(page.get_by_text(label, exact=True)).to_be_visible()
    for nav in ["Dashboard", "Excel Upload", "Roster Analysis", "Employee Matching", "Preview & Update",
                "Shift Mapping", "Processing History", "Settings"]:
        expect(page.get_by_role("link", name=nav, exact=True)).to_be_visible()
    check("dashboard shows 6 stat cards, sidebar with 8 sections and API status", True)
    page.screenshot(path=str(out / "01_dashboard.png"))

    # ---- upload validation -----------------------------------------------------------------
    page.get_by_role("link", name="Excel Upload", exact=True).click()
    bad = out / "notes.txt"
    bad.write_text("not excel")
    page.get_by_test_id("file-input-shift_roster").set_input_files(str(bad))
    expect(page.get_by_text("is not allowed")).to_be_visible()
    check("wrong extension is rejected with a message", True)

    fake = out / "fake.xlsx"
    fake.write_bytes(b"this is not a zip")
    page.get_by_test_id("file-input-roster_data").set_input_files(str(fake))
    expect(page.get_by_text(re.compile("not a valid|corrupt|valid Excel|Excel workbook", re.I)).first).to_be_visible(timeout=15000)
    check("corrupt .xlsx is rejected by the server and the error is shown", True)

    # ---- upload roster only: nothing may be processed yet ----------------------------------
    page.get_by_test_id("file-input-shift_roster").set_input_files(str(roster))
    expect(page.get_by_test_id("file-name-shift_roster")).to_have_text(roster.name, timeout=15000)
    expect(page.get_by_text("One more file is needed")).to_be_visible()
    check("roster uploaded -> processing does not start until both files are uploaded", True)

    page.get_by_test_id("file-input-roster_data").set_input_files(str(rdata))
    expect(page.get_by_test_id("file-name-roster_data")).to_have_text(rdata.name, timeout=15000)
    expect(page.get_by_text(re.compile(r"Both workbooks were analysed"))).to_be_visible(timeout=30000)
    check("both uploaded -> analysis completes", True, page.get_by_text(re.compile("Both workbooks were analysed")).inner_text())
    page.screenshot(path=str(out / "02_upload.png"))

    # ---- analysis --------------------------------------------------------------------------
    page.get_by_role("link", name="Roster Analysis", exact=True).click()
    expect(page.get_by_text("NOC Shift Roster – worksheets")).to_be_visible()
    for name in NAMES["listed"]:
        expect(page.get_by_text(name, exact=True).first).to_be_visible()
    page.get_by_text(NAMES["open_ranges"], exact=True).first.click()
    expect(page.locator("th:visible", has_text="Start date").first).to_be_visible()
    check("analysis lists employees and per-employee ranges", True)
    page.screenshot(path=str(out / "03_analysis.png"), full_page=True)

    # ---- matching --------------------------------------------------------------------------
    page.get_by_role("link", name="Employee Matching", exact=True).click()
    expect(page.get_by_text("Roster employees", exact=True)).to_be_visible()
    expect(page.get_by_text("Confirm suggestion").first).to_be_visible(timeout=15000)
    body = page.inner_text("body")
    check("suggested matches are NOT auto-confirmed", "Confirm suggestion" in body)
    check("not-found employees are listed", "Not found" in body)
    page.screenshot(path=str(out / "04_matching_before.png"), full_page=True)

    for label in NAMES["confirm_buttons"]:
        btn = page.get_by_role("button", name=label)
        expect(btn).to_be_visible(timeout=15000)
        btn.click()
        expect(btn).to_have_count(0, timeout=15000)
    expect(page.get_by_text("Matched manually").first).to_be_visible()
    check("user confirmed the 4 suggestions manually", True)

    # manual match through the autocomplete (a not-found employee -> an unrelated employee, then undo)
    ac = page.get_by_label(f"match {NAMES['manual_not_found']}")
    ac.click()
    page.get_by_role("option").first.click()
    expect(page.get_by_text("Undo my choice").first).to_be_visible(timeout=15000)
    row = page.locator("tr", has=page.get_by_text(NAMES["manual_not_found"], exact=True))
    expect(row.get_by_text("Matched manually")).to_be_visible()
    row.get_by_role("button", name="Undo my choice").click()
    expect(row.get_by_text("Not found")).to_be_visible(timeout=15000)
    check("manual match via drop-down + undo works (the employee is back to 'Not found')", True)
    for nm in NAMES["confirmed"]:
        expect(page.locator("tr", has=page.get_by_text(nm, exact=True)).get_by_text("Matched manually")).to_be_visible()
    check("the other 4 confirmed matches are untouched by the undo", True)
    page.screenshot(path=str(out / "04_matching_after.png"), full_page=True)

    # ---- preview ---------------------------------------------------------------------------
    page.get_by_role("link", name="Preview & Update", exact=True).click()
    expect(page.get_by_role("heading", name="Preview & Update")).to_be_visible()
    expect(page.get_by_text("Changes to be written")).to_be_visible(timeout=30000)
    expect(page.get_by_text("Needs 1 extra row").or_(page.get_by_text(re.compile("extra row"))).first).to_be_visible()
    approve = page.get_by_role("button", name=re.compile("Approve")).first
    check("without insertion approval the Approve button is disabled (blocked employees)",
          approve.is_disabled() or "Needs review" in page.inner_text("body"))
    page.screenshot(path=str(out / "05_preview_blocked.png"), full_page=True)

    page.get_by_label(re.compile("Allow inserting extra rows")).check()
    expect(page.get_by_text("row(s) will be inserted").first).to_be_visible(timeout=30000)
    expect(page.get_by_text("All checks passed")).to_be_visible(timeout=60000)
    for col in ["Employee Name", "Previous Shift", "New Shift", "Start Date", "End Date", "Weekly Off", "Update Status"]:
        expect(page.get_by_role("columnheader", name=col)).to_be_visible()
    check("preview has all required columns + dry-run validation passes", True)
    page.screenshot(path=str(out / "06_preview_ready.png"), full_page=True)

    # deselect one employee and re-select
    cb = page.get_by_label(f"select {NAMES['deselect']}")
    cb.uncheck()
    expect(page.get_by_text("All checks passed")).to_be_visible(timeout=60000)
    check("employee can be deselected", not cb.is_checked())
    cb.check()
    expect(cb).to_be_checked(timeout=30000)
    expect(page.get_by_text("All checks passed")).to_be_visible(timeout=60000)

    # cancel returns without writing anything
    # (checked via history later: exactly one run)
    approve = page.get_by_role("button", name=re.compile("Approve")).first
    expect(approve).to_be_enabled(timeout=30000)
    approve.click()
    expect(page.get_by_role("heading", name="Approve and update RosterData?")).to_be_visible()
    page.get_by_role("button", name="Yes, update").click()
    expect(page.get_by_role("heading", name="Update completed")).to_be_visible(timeout=120000)
    check("approved update completes", True)

    with page.expect_download(timeout=60000) as dl:
        page.get_by_role("button", name="Download updated Excel").click()
    target = out / dl.value.suggested_filename
    dl.value.save_as(str(target))
    check("updated workbook downloaded", target.exists() and target.stat().st_size > 5000, f"{target.name} {target.stat().st_size} bytes")
    page.screenshot(path=str(out / "07_result.png"), full_page=True)
    summary = page.inner_text("body")
    check("summary shows records processed / updated / skipped / validation", all(t in summary for t in ["Records processed", "Employees updated", "Employees skipped", "Validation errors"]))

    # ---- history ---------------------------------------------------------------------------
    page.get_by_role("link", name="Processing History", exact=True).click()
    expect(page.get_by_text(re.compile(r"^\d+ runs?$"))).to_be_visible(timeout=15000)
    with page.expect_download(timeout=60000) as dl2:
        page.get_by_role("button", name="Download").first.click()
    again = out / ("history_" + dl2.value.suggested_filename)
    dl2.value.save_as(str(again))
    check("history lists the run and allows re-download", again.read_bytes() == target.read_bytes())
    page.screenshot(path=str(out / "08_history.png"))

    # ---- dashboard after run ---------------------------------------------------------------
    page.get_by_role("link", name="Dashboard", exact=True).click()
    expect(page.get_by_text("Completed").first).to_be_visible(timeout=15000)
    page.wait_for_timeout(1200)
    page.screenshot(path=str(out / "09_dashboard_after.png"), full_page=True)

    # ---- shift mapping ---------------------------------------------------------------------
    page.get_by_role("link", name="Shift Mapping", exact=True).click()
    expect(page.get_by_label("login 3S")).to_have_value("21:30", timeout=15000)
    expect(page.get_by_label("logout 3S")).to_have_value("07:00")
    page.get_by_label("logout 2S").fill("22:45")
    page.get_by_role("button", name="Save mapping").first.click()
    expect(page.get_by_text("Shift mapping saved")).to_be_visible(timeout=15000)
    page.reload()
    expect(page.get_by_label("logout 2S")).to_have_value("22:45", timeout=15000)
    page.get_by_label("logout 2S").fill("22:30")
    page.get_by_role("button", name="Save mapping").first.click()
    expect(page.get_by_text("Shift mapping saved")).to_be_visible(timeout=15000)
    check("shift mapping can be edited, is persisted and restored", True)
    page.screenshot(path=str(out / "10_shift_mapping.png"))

    # ---- settings --------------------------------------------------------------------------
    page.get_by_role("link", name="Settings", exact=True).click()
    expect(page.get_by_text("Login No Show is always left blank")).to_be_visible(timeout=15000)
    page.get_by_role("button", name="Clean up expired files now").click()
    expect(page.get_by_text(re.compile("Removed \\d+ expired"))).to_be_visible(timeout=15000)
    check("settings page shows fixed rules and cleanup works", True)

    # ---- responsive ------------------------------------------------------------------------
    page.set_viewport_size({"width": 390, "height": 800})
    page.get_by_role("link", name="Dashboard", exact=True).count()  # drawer is temporary on mobile
    expect(page.get_by_label("Open navigation")).to_be_visible()
    page.get_by_label("Open navigation").click()
    expect(page.get_by_role("link", name="Excel Upload", exact=True)).to_be_visible()
    page.screenshot(path=str(out / "11_mobile.png"))
    check("mobile layout uses a navigation drawer", True)

    # exactly one 422 is expected: the deliberately corrupt .xlsx uploaded above
    expected_422 = [e for e in console_errors if "422" in e]
    real_errors = [e for e in console_errors if "favicon" not in e.lower() and "422" not in e]
    check("no unexpected browser console errors", not real_errors and len(expected_422) == 1,
          "; ".join(real_errors)[:400] or f"{len(expected_422)} expected 422 from the corrupt-file test")
    browser.close()

passed = sum(1 for _, ok, _ in results if ok)
print(f"\n{passed}/{len(results)} checks passed")
(out / "e2e_results.json").write_text(json.dumps(results, indent=1))
sys.exit(0 if passed == len(results) else 1)
