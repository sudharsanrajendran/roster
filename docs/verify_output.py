"""Independent verification of an updated RosterData workbook (does not use the application's own validator).

Usage:  python verify_output.py <original.xlsx> <updated.xlsx> "Employee A,Employee B,..."
        (the employee names, exactly as written in RosterData, that were supposed to be updated)

Checks (layout of the standard RosterData upload template: names in column B, dates C/D, times G/H,
        Login/Logout No Show I/J, NextDayLogout K, weekly offs L-N):
  * every employee NOT in the list is byte-for-byte unchanged in values, styles and row heights
  * title / header rows, sheet order, column widths, freeze panes unchanged
  * Login/Logout No Show empty, NextDayLogout = Y only on 3S (21:30-07:00) rows and never N
"""
import sys
from copy import copy
from openpyxl import load_workbook

orig_p, out_p = sys.argv[1], sys.argv[2]
LISTED = {n.strip() for n in sys.argv[3].split(",") if n.strip()}
wo, wn = load_workbook(orig_p), load_workbook(out_p)
ok = True
def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL "), name, detail)

check("sheet names/order/visibility identical", [(s.title, s.sheet_state) for s in wo.worksheets] == [(s.title, s.sheet_state) for s in wn.worksheets],
      str([s.title for s in wn.worksheets]))
so, sn = wo["Sheet0"], wn["Sheet0"]

def sig(c):
    return (copy(c.font), copy(c.fill), copy(c.border), copy(c.alignment), c.number_format, copy(c.protection))
def row_vals(ws, r): return tuple(ws.cell(r, c).value for c in range(1, 15))
def row_sig(ws, r): return tuple(sig(ws.cell(r, c)) for c in range(1, 15))

# header block rows 1-2 identical (values + style)
check("title/header rows 1-2 identical (values & styles)",
      all(row_vals(so, r) == row_vals(sn, r) and row_sig(so, r) == row_sig(sn, r) for r in (1, 2)))
check("column widths identical", {k: v.width for k, v in so.column_dimensions.items()} == {k: v.width for k, v in sn.column_dimensions.items()})
check("freeze panes identical", so.freeze_panes == sn.freeze_panes, str(sn.freeze_panes))

orig_rows = [r for r in range(3, so.max_row + 1) if so.cell(r, 2).value not in (None, "")]
out_rows = [r for r in range(3, sn.max_row + 1) if sn.cell(r, 2).value not in (None, "")]
o_keep = [r for r in orig_rows if so.cell(r, 2).value not in LISTED]
n_keep = [r for r in out_rows if sn.cell(r, 2).value not in LISTED]
check("unlisted employees: same count and order", len(o_keep) == len(n_keep), f"{len(o_keep)} vs {len(n_keep)}")
diff_vals = [(a, b) for a, b in zip(o_keep, n_keep) if row_vals(so, a) != row_vals(sn, b)]
diff_style = [(a, b) for a, b in zip(o_keep, n_keep) if row_sig(so, a) != row_sig(sn, b)]
diff_h = [(a, b) for a, b in zip(o_keep, n_keep) if so.row_dimensions[a].height != sn.row_dimensions[b].height]
check("unlisted employees: ALL cell values unchanged", not diff_vals, str(diff_vals[:3]))
check("unlisted employees: fonts/fills/borders/alignment/number formats/protection unchanged", not diff_style, str(diff_style[:3]))
check("unlisted employees: row heights unchanged", not diff_h)

# listed employees
rows_by = {}
for r in out_rows:
    n = sn.cell(r, 2).value
    if n in LISTED: rows_by.setdefault(n, []).append(r)
check("all listed employees are present in the output", set(rows_by) == LISTED, str({k: len(v) for k, v in rows_by.items()}))
bad_ns, bad_nd, bad_fmt = [], [], []
for n, rs in rows_by.items():
    for r in rs:
        shift = sn.cell(r, 7).value, sn.cell(r, 8).value
        if sn.cell(r, 9).value not in (None, "") or sn.cell(r, 10).value not in (None, ""): bad_ns.append(r)
        nd = sn.cell(r, 11).value
        night = shift == ("21:30", "07:00")
        if (night and nd != "Y") or (not night and nd not in (None, "")): bad_nd.append((r, nd))
        for c in (3, 4):
            v = sn.cell(r, c).value
            if not (isinstance(v, str) and len(v) == 10 and v[2] == "/" and v[5] == "/"): bad_fmt.append((r, c, v))
check("Login/Logout No Show are genuinely empty on every updated row", not bad_ns, str(bad_ns))
check("NextDayLogout = Y only on 3S rows; blank (never N) elsewhere", not bad_nd, str(bad_nd))
check("dates are dd/mm/yyyy text like the template", not bad_fmt, str(bad_fmt[:3]))
allvals = {sn.cell(r, c).value for r in out_rows for c in (9, 10, 11)}
check("no 'N'/0/FALSE anywhere in the 3 flag columns", not ({"N", 0, False, "FALSE"} & allvals), str(allvals))
# style of every written row matches the original employee row style
import itertools
sty_bad = []
for n, rs in rows_by.items():
    o = next(r for r in orig_rows if so.cell(r, 2).value == n)
    for r in rs:
        if row_sig(sn, r) != row_sig(so, o): sty_bad.append((n, r))
check("every written/inserted row carries the employee's original cell styles", not sty_bad, str(sty_bad[:3]))
print("\nROWS WRITTEN:")
for n, rs in rows_by.items():
    for r in rs:
        print(f"  r{r:<3} {n:<18} {sn.cell(r,3).value} -> {sn.cell(r,4).value}  {sn.cell(r,7).value}-{sn.cell(r,8).value}  NDL={sn.cell(r,11).value!r}  WO={[sn.cell(r,c).value for c in (12,13,14)]}")
print("\nOVERALL:", "ALL PASS" if ok else "FAILURES")
sys.exit(0 if ok else 1)
