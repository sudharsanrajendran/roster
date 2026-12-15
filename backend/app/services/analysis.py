"""Orchestrates the analysis of the roster workbook(s) and the RosterData template
(parse -> combine -> segment -> flag).

Several team rosters (e.g. NOC, AWS, Zscaler) can be analysed together. Each roster file keeps its own
shift timings (a "1S" in one team's legend never changes the times of another team), the employees of
all files are combined by name, and anything that could assign one person's shifts to someone else is
flagged for confirmation instead of being merged silently.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from ..utils.files import get_upload
from ..utils.normalize import norm_name
from . import history
from .roster_parser import SheetParse, parse_roster
from .rosterdata_inspector import RosterDataInfo, inspect_rosterdata
from .segmenter import build_days, describe_uncovered, segment
from .shift_mapping import ShiftMap, norm_code


MAX_ROSTER_FILES = 20


@dataclass
class RosterSource:
    """One uploaded roster workbook (one team)."""
    index: int
    file_id: str
    meta: dict[str, Any]
    path: Path
    team: str
    sheets: list[SheetParse]
    shift_map: ShiftMap


@dataclass
class AnalysisContext:
    roster_meta: dict[str, Any]
    rd_meta: dict[str, Any]
    roster_path: Path
    rd_path: Path
    sheets: list[SheetParse]
    employees: list[dict[str, Any]]      # roster employees with ranges / issues
    rd: RosterDataInfo
    shift_map: ShiftMap
    global_issues: list[dict[str, str]]
    blockers: list[str]
    sources: list[RosterSource] = field(default_factory=list)

    @property
    def multi(self) -> bool:
        return len(self.sources) > 1

    @property
    def roster_filenames(self) -> list[str]:
        return [src.meta["filename"] for src in self.sources] or [self.roster_meta["filename"]]

    @property
    def ready(self) -> bool:
        return not self.blockers


def _usable(sp: SheetParse) -> bool:
    return sp.include and sp.detected and not sp.needs_mapping


def _team_label(filename: str) -> str:
    """A readable team / file label from the uploaded file name (no hard-coded team names)."""
    stem = Path(filename or "Roster").stem
    label = re.sub(r"[_\-]+", " ", stem)
    label = re.sub(r"\s+", " ", label).strip()
    return label[:60] or "Roster"


def _employee_map(files: list[int], maps: dict[int, ShiftMap], codes_used: set[str]) -> tuple[ShiftMap, list[str]]:
    """Shift map for one employee: the map of their roster file, or - when the employee appears in several
    team rosters - a map combining those files' legends. A code whose timings differ between those rosters
    is reported instead of picking one of them."""
    if len(files) == 1:
        return maps[files[0]], []
    first = maps[files[0]]
    legend: dict[str, dict[str, str]] = {}
    problems: list[str] = []
    for code in sorted(codes_used):
        seen = {fi: maps[fi].times(code) for fi in files if maps[fi].classify(code) == "shift"}
        distinct = {t for t in seen.values() if t}
        if len(distinct) > 1:
            problems.append(f"Shift '{code}' has different timings in the rosters this employee appears in "
                            f"({', '.join(sorted(f'{a}-{b}' for a, b in distinct))})")
    for fi in files:
        for code, t in maps[fi].legend.items():
            legend.setdefault(code, t)
    return ShiftMap(codes=first.codes, legend=legend, rules=first.rules), problems


def build_roster_employees(sheets: list[SheetParse] | list[RosterSource], shift_map: ShiftMap | None = None
                           ) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Combine the employees of every usable roster sheet (of one or several roster files).

    Accepts either the sheets of a single roster (with its ``shift_map``) or a list of RosterSource.
    """
    if sheets and isinstance(sheets[0], RosterSource):
        sources: list[RosterSource] = list(sheets)  # type: ignore[arg-type]
    else:
        assert shift_map is not None
        sources = [RosterSource(0, "", {"filename": ""}, Path("."), "", list(sheets), shift_map)]  # type: ignore[arg-type]
    multi = len(sources) > 1
    maps = {src.index: src.shift_map for src in sources}

    merged: dict[str, dict[str, Any]] = {}
    clashes: set[str] = set()      # names used by different people (different employee ids) in different rosters
    global_issues: list[dict[str, str]] = []
    for src in sources:
        for sp in src.sheets:
            if not _usable(sp):
                continue
            label = f"{src.team} · {sp.sheet}" if multi else sp.sheet
            counts: dict[str, int] = {}
            for e in sp.employees:
                counts[norm_name(e["name"])] = counts.get(norm_name(e["name"]), 0) + 1
            for e in sp.employees:
                n = norm_name(e["name"])
                dup = counts[n] > 1
                if dup:
                    key = f"{n}#row{e['row']}" if not multi else f"{n}#{src.index + 1}row{e['row']}"
                else:
                    key = n
                    other = merged.get(key)
                    if multi and other is not None and src.index not in other["files"] and e.get("emp_id") \
                            and other["emp_id"] and _norm_id(e["emp_id"]) != _norm_id(other["emp_id"]):
                        # same name, different employee id in another team's roster: two different people
                        clashes.add(n)
                        key = f"{n}@{src.index + 1}"
                    elif n in clashes and src.index not in (other or {}).get("files", []):
                        key = f"{n}@{src.index + 1}"
                emp = merged.setdefault(key, {"key": key, "name": e["name"], "norm": n, "duplicate": dup,
                                              "sheets": [], "rows": {}, "entries": {}, "conflicts": [],
                                              "emp_id": None, "files": [], "teams": [], "id_files": set()})
                if e.get("emp_id") and not emp["emp_id"]:
                    emp["emp_id"] = e["emp_id"]
                if e.get("emp_id"):
                    emp["id_files"].add(src.index)
                if src.index not in emp["files"]:
                    emp["files"].append(src.index)
                    emp["teams"].append(src.team)
                emp["sheets"].append(label)
                emp["rows"][label] = e["row"]
                for d, code in zip(sp.dates, e["codes"]):
                    prev = emp["entries"].get(d)
                    if prev and code and norm_code(prev) != norm_code(code):
                        emp["conflicts"].append(d)
                    if code or d not in emp["entries"]:
                        emp["entries"][d] = code
    # a clash found late (second file) also marks the first person's entry
    for emp in merged.values():
        emp["name_clash"] = emp["norm"] in clashes

    out: list[dict[str, Any]] = []
    for emp in merged.values():
        dates = sorted(emp["entries"])
        codes = [emp["entries"][d] for d in dates]
        emp_map, map_problems = _employee_map(emp["files"], maps, {norm_code(c) for c in codes if c})
        days = build_days(dates, codes, emp_map)
        seg = segment(days)
        issues = list(seg.issues) + describe_uncovered(seg.uncovered)
        blockers: list[str] = list(map_problems)
        if emp["duplicate"]:
            issues.append({"level": "warning", "message": "Name appears more than once on the same roster sheet"})
        if emp["name_clash"]:
            issues.append({"level": "warning", "message":
                           "The same name is used with a different employee ID in another team's roster"})
        if len(emp["teams"]) > 1:
            issues.append({"level": "info", "message":
                           "Appears in the rosters of " + ", ".join(emp["teams"]) + "; the entries were combined"})
        if emp["conflicts"]:
            days_txt = ", ".join(d.strftime("%d/%m/%Y") for d in sorted(set(emp["conflicts"]))[:5])
            if len(emp["teams"]) > 1:
                blockers.append(f"The {' and '.join(emp['teams'])} files give different shifts for {days_txt}")
            else:
                blockers.append("Conflicting roster entries for " + days_txt)
        ranges: list[dict[str, Any]] = []
        for r in seg.ranges:
            times = emp_map.times(r.shift)
            if times is None:
                blockers.append(f"No login/logout time is mapped for shift code '{r.shift}'")
            if len(r.weekly_off) > 3:
                blockers.append(
                    f"{r.start:%d/%m}-{r.end:%d/%m} has {len(r.weekly_off)} different weekly-off weekdays; "
                    "RosterData holds at most three")
            ranges.append({
                "shift": r.shift,
                "start": r.start.isoformat(),
                "end": r.end.isoformat(),
                "weekly_off": r.weekly_off_names,
                "weekly_off_weekdays": r.weekly_off,
                "work_days": r.work_days,
                "off_days": r.off_days,
                "login": times[0] if times else None,
                "logout": times[1] if times else None,
                "mapped": times is not None,
                "time_source": emp_map.source(r.shift) if times else None,
                "next_day_logout": emp_map.next_day_logout(r.shift),
                "notes": r.notes,
                "exceptions": [{"date": x.d.isoformat(), "code": x.code, "kind": x.kind} for x in r.exceptions],
            })
        if not ranges:
            blockers.append("No working-shift days were found for this employee")
        item = {
            "key": emp["key"], "name": emp["name"], "duplicate": emp["duplicate"],
            "sheets": emp["sheets"], "rows": emp["rows"],
            "period": ({"start": dates[0].isoformat(), "end": dates[-1].isoformat()} if dates else None),
            "day_count": len(dates),
            "ranges": ranges, "issues": issues, "blockers": list(dict.fromkeys(blockers)),
            "uncovered": [{"date": d.d.isoformat(), "code": d.code, "kind": d.kind} for d in seg.uncovered],
            "_days": [(d.d.isoformat(), d.code, d.kind) for d in days],   # internal, used by the validator
            "_emp_id": emp["emp_id"],   # internal: only compared with RosterData ids, never returned
            "_shift_map": emp_map,      # internal: the timings that apply to this employee
            # internal: every roster this person appears in carries their employee id (an id match is then
            # proof for all of their combined days, not only for one team's)
            "_ids_complete": set(emp["files"]) <= emp["id_files"],
        }
        if multi:
            item.update(teams=emp["teams"], team=", ".join(emp["teams"]),
                        multi_team=len(emp["teams"]) > 1, name_clash=emp["name_clash"])
        out.append(item)
    return out, global_issues


def _norm_id(v: object) -> str:
    return re.sub(r"[^0-9a-z]", "", str(v or "").lower()).lstrip("0")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _roster_ids(roster_id: str, extra_ids: list[str] | None) -> list[str]:
    ids: list[str] = []
    for fid in [roster_id, *(extra_ids or [])]:
        if fid and fid not in ids:
            ids.append(fid)
    if len(ids) > MAX_ROSTER_FILES:
        from ..config import AppError
        raise AppError(f"At most {MAX_ROSTER_FILES} roster files can be processed together.", 400,
                       code="too_many_rosters")
    return ids


def analyze(roster_id: str, rd_id: str, roster_overrides: dict[str, dict[str, Any]] | None = None,
            rd_overrides: dict[str, Any] | None = None, roster_ids: list[str] | None = None,
            roster_overrides_by_file: dict[str, dict[str, dict[str, Any]]] | None = None) -> AnalysisContext:
    """Analyse one or several roster workbooks against the RosterData template.

    ``roster_id`` is the first (or only) roster; ``roster_ids`` may list further team rosters.
    ``roster_overrides`` apply to the first roster, ``roster_overrides_by_file`` to any roster by file id.
    """
    ids = _roster_ids(roster_id, roster_ids)
    rules = history.business_rules()
    global_issues: list[dict[str, str]] = []
    sources: list[RosterSource] = []
    seen_hash: dict[str, str] = {}
    labels: dict[str, int] = {}
    for fid in ids:
        path, meta = get_upload(fid, "shift_roster")
        digest = _sha256(path)
        if digest in seen_hash:
            global_issues.append({"level": "warning", "message":
                                  f"'{meta.get('filename')}' is identical to '{seen_hash[digest]}' and was ignored."})
            continue
        seen_hash[digest] = meta.get("filename") or fid
        overrides = dict((roster_overrides_by_file or {}).get(fid) or {})
        if fid == roster_id and roster_overrides:
            overrides.update(roster_overrides)
        sheets = parse_roster(path, overrides or None, meta.get("filename"))
        for sp in sheets:  # a sheet that is not a roster is excluded unless the user maps it explicitly
            if not sp.detected and not overrides.get(sp.sheet, {}).get("include"):
                sp.include = False
        legend: dict[str, dict[str, str]] = {}
        for sp in sheets:       # shift timings written in any sheet of this roster workbook (legend block)
            for code, t in sp.legend.items():
                legend.setdefault(code, t)
        team = _team_label(meta.get("filename") or "")
        labels[team] = labels.get(team, 0) + 1
        if labels[team] > 1:
            team = f"{team} ({labels[team]})"
        sources.append(RosterSource(len(sources), fid, meta, path, team, sheets,
                                    ShiftMap(legend=legend, rules=rules)))
    multi = len(sources) > 1

    employees, emp_issues = build_roster_employees(sources)
    global_issues.extend(emp_issues)
    for src in sources:
        prefix = f"{src.team}: " if multi else ""
        for c in src.shift_map.legend_conflicts():
            global_issues.append({"level": "warning", "message":
                                  f"{prefix}Shift {c['code']}: the roster states {c['roster_login']}–"
                                  f"{c['roster_logout']} but the saved Shift Mapping uses {c['saved_login']}–"
                                  f"{c['saved_logout']}. The saved mapping is used; update it on the Shift Mapping "
                                  "page if the roster is right."})
    if multi:
        n_multi = sum(1 for e in employees if e.get("multi_team"))
        n_clash = sum(1 for e in employees if e.get("name_clash"))
        if n_multi:
            global_issues.append({"level": "info", "message":
                                  f"{n_multi} employee(s) appear in more than one team roster; their days were "
                                  "combined and must be confirmed before they are updated."})
        if n_clash:
            global_issues.append({"level": "warning", "message":
                                  f"{n_clash} roster entries share a name with a different employee ID in another "
                                  "team's roster; they are kept apart and need a manual match."})
    rd_path, rd_meta = get_upload(rd_id, "roster_data")
    rd = inspect_rosterdata(rd_path, rd_overrides)

    blockers: list[str] = []
    all_sheets = [sp for src in sources for sp in src.sheets]
    if not any(_usable(s) for s in all_sheets):
        blockers.append("No roster worksheet could be analysed confidently - confirm the column mapping.")
    for src in sources:
        if multi and not any(_usable(s) for s in src.sheets):
            blockers.append(f"Roster '{src.meta.get('filename')}': no worksheet could be analysed confidently - "
                            "check that it is a shift roster, or remove it.")
        for sp in src.sheets:
            if sp.include and sp.needs_mapping and sp.detected:
                where = f"'{src.meta.get('filename')}' sheet '{sp.sheet}'" if multi else f"sheet '{sp.sheet}'"
                blockers.append(f"Roster {where}: confirm the detected mapping before processing.")
    if rd.needs_mapping:
        blockers.append("RosterData columns could not be identified - map the columns before processing.")

    for src in sources:
        prefix = f"{src.team}: " if multi else ""
        codes: dict[str, int] = {}
        for sp in src.sheets:
            if _usable(sp):
                for c, n in sp.codes_found.items():
                    codes[c] = codes.get(c, 0) + n
        unknown = sorted(c for c in codes if src.shift_map.classify(c) == "unknown")
        if unknown:
            global_issues.append({"level": "warning", "message":
                                  prefix + "Unrecognised roster code(s): " + ", ".join(unknown) +
                                  ". Add them on the Shift Mapping page; days with these codes are left unchanged."})
        unmapped = sorted(c for c in codes if src.shift_map.classify(c) == "shift" and not src.shift_map.times(c))
        if unmapped:
            global_issues.append({"level": "error", "message":
                                  prefix + "Shift code(s) without login/logout times: " + ", ".join(unmapped) +
                                  ". Employees using them cannot be updated until the times are mapped."})

    if multi:   # a map for display purposes only; every employee is processed with their own team's timings
        legend: dict[str, dict[str, str]] = {}
        for src in sources:
            for code, t in src.shift_map.legend.items():
                legend.setdefault(code, t)
        shift_map = ShiftMap(codes=sources[0].shift_map.codes, legend=legend, rules=rules)
    else:
        shift_map = sources[0].shift_map
    first = sources[0]
    return AnalysisContext(first.meta, rd_meta, first.path, rd_path, all_sheets, employees, rd, shift_map,
                           global_issues, blockers, sources)


def _codes_api(ctx: AnalysisContext) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    srcs = ctx.sources or [RosterSource(0, "", ctx.roster_meta, ctx.roster_path, "", ctx.sheets, ctx.shift_map)]
    for src in srcs:
        codes: dict[str, int] = {}
        for sp in src.sheets:
            if _usable(sp):
                for c, n in sp.codes_found.items():
                    codes[c] = codes.get(c, 0) + n
        m = src.shift_map
        for c, n in sorted(codes.items()):
            t = m.times(c) or (None, None)
            item = {"code": c, "count": n, "type": m.classify(c), "login": t[0], "logout": t[1],
                    "source": m.source(c),
                    "next_day_logout": m.next_day_logout(c) if m.classify(c) == "shift" else False}
            if ctx.multi:
                item["team"] = src.team
            out.append(item)
    return out


def _legend_conflicts_api(ctx: AnalysisContext) -> list[dict[str, str]]:
    if not ctx.multi:
        return ctx.shift_map.legend_conflicts()
    return [{**c, "team": src.team} for src in ctx.sources for c in src.shift_map.legend_conflicts()]


def analysis_to_api(ctx: AnalysisContext) -> dict[str, Any]:
    out = {
        "ready": ctx.ready,
        "blockers": ctx.blockers,
        "issues": ctx.global_issues,
        "roster": {
            "file": {"file_id": ctx.roster_meta["file_id"], "filename": ctx.roster_meta["filename"],
                     "size": ctx.roster_meta["size"]},
            "sheets": [s.to_api() for s in ctx.sheets],
            "employee_count": len(ctx.employees),
            "codes": _codes_api(ctx),
            "legend_conflicts": _legend_conflicts_api(ctx),
            "employees": [{k: v for k, v in e.items() if not k.startswith("_")} for e in ctx.employees],
        },
        "rosterdata": {
            "file": {"file_id": ctx.rd_meta["file_id"], "filename": ctx.rd_meta["filename"],
                     "size": ctx.rd_meta["size"]},
            **ctx.rd.to_api(),
        },
    }
    if ctx.multi:
        out["roster"]["files"] = [
            {"file_id": src.file_id, "filename": src.meta["filename"], "size": src.meta.get("size"),
             "team": src.team, "sheets": [s.to_api() for s in src.sheets],
             "employees": sum(1 for e in ctx.employees if src.team in e.get("teams", []))}
            for src in ctx.sources]
    return out
