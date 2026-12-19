# NOC Shift Roster Automation System

Upload the **NOC Shift Roster** and the **RosterData** workbook, review what will change, approve, and download an
updated RosterData workbook. Only employees that are listed in the NOC Shift Roster are ever modified; the original
Excel formatting is preserved and the original upload is never overwritten.

* **Frontend:** React 18 · TypeScript · MUI 6 · Axios · Recharts · Vite
* **Backend:** Python 3.11+ · FastAPI · Pandas (reads the roster grid) · OpenPyXL (edits the RosterData workbook in place)

---

## 1. Project structure

```
noc-roster-automation/
├── README.md
├── docs/
│   ├── verify_output.py          independent checker: original vs. updated workbook
│   └── test-evidence/            browser-test screenshots + results of the end-to-end run
├── backend/
│   ├── requirements.txt
│   ├── pytest.ini
│   ├── uploads/                  temporary uploads (private, never served; kept until the browser page is refreshed, then expire after the TTL)
│   ├── outputs/                  generated workbooks (+ outputs/backups/ = backup of every original RosterData)
│   ├── data/                     shift mapping, settings and processing history (JSON)
│   ├── tests/                    95 automated tests (pytest)
│   └── app/
│       ├── main.py               FastAPI app, CORS, error handlers, optional serving of frontend/dist
│       ├── config.py             limits, folders, business constants
│       ├── models/schemas.py     request models
│       ├── routers/              upload.py · analysis.py · processing.py · system.py
│       ├── utils/                files.py (safe uploads) · xlsx_safety.py · normalize.py
│       └── services/
│           ├── roster_parser.py        dynamic detection of the roster grid (no fixed sheet/row/column)
│           ├── segmenter.py            employee days -> shift ranges (start/end/weekly-off)
│           ├── rosterdata_inspector.py dynamic detection of RosterData columns / rows / validations
│           ├── matcher.py              employee matching (never auto-matches ambiguous names)
│           ├── analysis.py planner.py  analysis + the change plan shown in the preview
│           ├── updater.py              in-place OpenPyXL update (cell values only) + safe row insertion
│           ├── validator.py            original-vs-updated comparison (formatting, cells, business rules)
│           ├── processor.py            preview (dry run) and approved processing
│           ├── shift_mapping.py        editable shift code -> login/logout times
│           └── history.py              processing history + settings
└── frontend/
    ├── package.json · vite.config.ts · tsconfig.json
    ├── e2e/e2e_flow.py           browser end-to-end test (Playwright + Chrome)
    └── src/
        ├── components/           AppLayout, FileDropzone, MappingDialogs, common widgets
        ├── pages/                Dashboard, Upload, Analysis, Matching, Preview, ShiftMapping, History, Settings
        ├── services/             api.ts (Axios client), format.ts
        ├── hooks/                useWorkflow.tsx (state of the whole workflow), useHistory.ts
        └── types/                TypeScript types of the API
```

## 2. Install

Requirements: **Python 3.11+** (tested with 3.14), **Node.js 18.18+**. (LibreOffice is optional – it is only needed to accept legacy `.xls` rosters.)

```bash
# backend
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt                    # runtime + test tools (requirements.txt = runtime only)

# frontend
cd ../frontend
npm install
```

## 3. Start

**Development (two terminals)**

```bash
# terminal 1 – API on http://localhost:8000   (docs: http://localhost:8000/docs)
cd backend && uvicorn app.main:app --host 127.0.0.1 --port 8000

# terminal 2 – UI on http://localhost:5173   (proxies /api to port 8000)
cd frontend && npm run dev
```

Open **http://localhost:5173**.

**Single server (production style)**

```bash
cd frontend && npm run build          # type-checks and builds frontend/dist
cd ../backend && uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open **http://localhost:8000** – FastAPI serves the built UI and the API from one origin.

Optional environment variables: `NOC_UPLOAD_DIR`, `NOC_OUTPUT_DIR`, `NOC_DATA_DIR` (storage folders),
`VITE_BACKEND_URL` (dev proxy target), `VITE_API_URL` (call a different API origin from the UI).

## 4. How to use it

1. **Excel Upload** – drop/browse the roster (`.xlsx/.xlsm/.xls`) and the RosterData workbook (`.xlsx`). Extension, size
   (20 MB), content and safety are validated; nothing is processed until both files are present.
2. **Roster Analysis** – shows what was detected (sheets, period, employees, shift codes, calculated ranges). If detection
   is not confident, *Map columns* lets you tell the application where the dates/names are – for either workbook.
3. **Employee Matching** – exact, unique names (trimmed, case-insensitive) are matched automatically. Similar names are only
   *suggested*, duplicates/ambiguous names are flagged – you confirm, pick manually, or ignore. Unmatched employees are never touched.
4. **Preview & Update** – table with Employee Name, Previous Shift, New Shift, Start Date, End Date, Weekly Off and Update
   Status, per-employee select/deselect, validation warnings, and a *dry-run validation* that already compares the
   would-be output with your original. **Approve & Update** writes the new file; **Cancel** writes nothing.
5. **Download** the updated workbook; summary shows records processed / employees updated / skipped / validation errors.
6. **Processing History** lists every run with re-download; **Shift Mapping** edits shift code → login/logout time;
   **Settings** controls retention and the default for row insertion.

### Business rules (fixed – cannot be switched off)

| Field | Rule for every updated record |
|---|---|
| LoginNoShow / LogoutNoShow | **left genuinely empty** (existing values removed; never `N`, `Y`, `0` or `FALSE`) |
| NextDayLogout | **`Y` only for 3S night shift**; empty for 1S/2S; never `N` |
| Dates / times | `dd/mm/yyyy` and `HH:mm` text, exactly like the template |
| Weekly Off 1-3 | full weekday names, only the weekday(s) that are off inside that date range |
| Other employees | rows, values, styles and row heights unchanged |

Seeded shift times (editable on *Shift Mapping*): **1S 06:30–15:30 · 2S 13:30–22:30 · 3S 22:00–07:00 (next day)**.
A shift code without times blocks the employee instead of guessing.

### How date ranges are calculated

For each employee the roster day sequence is split into ranges in which **one shift** applies and the **weekly-off weekdays
are consistent** (a weekday that is off in a range may not be a working day in the same range). One RosterData row = one
range. Leave (SL, CL, PL, CO …) and holiday (H, HL …) days are never inside a row: the row ends the day before
and the next working day starts a new row (SL on 04/01 → row ends 03/01, next row starts 05/01). Weekly offs do not
cut a row. Skipped leave / holiday / blank days are listed as *not covered* – nothing is invented. When an employee needs more ranges than rows, extra rows are inserted directly
below the employee’s existing rows – only after you explicitly enable *Allow inserting extra rows* and only when a safety
pre-check passes (no formulas/tables/merged cells below the data).

## 5. Formatting preservation (requirement 19)

* The workbook is **never rebuilt**: it is loaded with OpenPyXL and modified in place; only `cell.value` of the targeted
  cells is written (existing cell styles are kept; inserted rows copy the style of the employee’s existing row).
* The result is saved as a **new file**; the uploaded original is hashed before/after (must be identical) and a backup copy
  is stored in `outputs/backups/`.
* Before a file can be downloaded it is compared with the original by **two independent methods** – the OpenPyXL object model
  and the raw XML (resolved cell style, type and value of every cell) – covering sheets, titles, unrelated cells, fonts, fills,
  borders, alignment, number formats, protection, row heights, column widths, merged cells, freeze panes, print layout,
  data validations, conditional formats, defined names, comments and package parts, plus the business rules and a day-by-day
  reconstruction of the roster from the written rows.
* **If any check fails, no file is offered** and the reasons are shown instead of silently changing the workbook.
  Workbooks containing features OpenPyXL cannot round-trip (charts, pictures, pivot tables, slicers, external links, macros,
  form controls, tables …) are refused at upload with the message `formatting_not_guaranteed`.

## 6. REST API

| Method & path | Purpose |
|---|---|
| `POST /api/upload/shift-roster` | upload the NOC Shift Roster (multipart `file`) |
| `POST /api/upload/roster-data` | upload the RosterData workbook |
| `DELETE /api/upload/{file_id}` | discard an upload |
| `POST /api/analyze` | analyse both workbooks (supports column-mapping overrides) |
| `POST /api/match-employees` | match roster employees with RosterData (supports manual matches / ignore) |
| `POST /api/preview` | change plan + dry-run validation (writes nothing) |
| `POST /api/process` | generate the updated workbook (requires `approved: true` and the previewed `plan_hash`) |
| `GET /api/download/{file_id}` | download a generated workbook |
| `GET /api/history` | processing history |
| `GET /api/health` | health check |
| `GET/PUT /api/shift-mapping` · `GET/PUT /api/settings` · `POST /api/maintenance/cleanup` | configuration |

Interactive documentation: `http://localhost:8000/docs`.

## 7. Security

* uploads are checked for extension, size, magic bytes, zip structure (zip-bomb / path-traversal entries) and active content;
  macros/ActiveX are never executed; files get random server-side names and sanitised display names;
* `uploads/` and `outputs/` are not exposed as static folders – downloads go only through `/api/download/{file_id}` for ids of
  generated files (uploads cannot be downloaded); ids are validated (32 hex chars) so no path can be injected;
* temporary uploads stay usable until the browser page is refreshed and expire after the configured TTL; generated files and backups are
  retained for the configured number of days.

## 8. Tests

```bash
cd backend && python -m pytest -q            # 95 tests
```

Covers uploads and safety, dynamic roster detection (3 layouts), segmentation, matching, the updater, 20+ tamper cases for the
validator, API contract, history/settings, and an acceptance test on the real roster + RosterData files.

```bash
# full browser test of the real workflow (needs: pip install playwright, Chrome; servers running)
python frontend/e2e/e2e_flow.py <roster.xlsx> <rosterdata.xlsx> /tmp/e2e_out [http://127.0.0.1:5173]

# independent check of any generated file against its original
python docs/verify_output.py <original.xlsx> <updated.xlsx> "Employee A,Employee B"
```

Results of the last run: `backend` **95 passed**; browser end-to-end **22/22 checks passed**; independent verifier
**14/14 checks passed** (screenshots and results in `docs/test-evidence/`).

## 9. Known limitations

* RosterData must be an **`.xlsx`** (`.xls` and `.xlsm` are rejected so that formatting can be guaranteed); a `.xls` roster needs LibreOffice on the server.
* Roster layout supported: one row per employee, one column per day (any sheet/row/column position, any month-year, several month sheets).
  Other layouts need a different parser.
* Holiday / leave / unassigned days have no representation in RosterData and are reported for manual handling.
* The "no duplicate records" rule is interpreted as *no duplicate date-range rows per employee*; one employee may legitimately have several rows
  (one per shift/weekly-off range) – this is what the template’s From/To Date design expects.
* OpenPyXL stores text as inline strings (no `sharedStrings.xml`) – the file is valid and opens identically in Excel/LibreOffice.
  When rows are inserted, data-validation ranges that cover the insertion point grow by the number of inserted rows (the same as Excel does).
* Sign-in: optional Microsoft Entra ID sign-in (on when the `VITE_AUTH_*` / `NOC_AUTH_*` settings are present – required for hosted use, see DEPLOYMENT.md section 3). Without them, e.g. on your own machine, there is no sign-in. All signed-in users share the same history and saved matches (no per-user separation).
* The bundled JS is ~1 MB (MUI + Recharts); fine on an intranet, split with dynamic imports if needed.

## Deployment

See [DEPLOYMENT.md](DEPLOYMENT.md) for GitHub, Vercel (frontend) and backend hosting instructions,
the environment variables, and the data-protection checklist.
