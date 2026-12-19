"""Turn one employee's day-by-day roster codes into RosterData date ranges.

A RosterData row describes a *date range* with one shift (login / logout time) and up to three
weekly-off weekdays. For a month in which the shift (or the weekly-off pattern) changes, an
employee therefore needs one row per range.

Rules (never inventing dates):

1. A range starts on a working-shift day and extends while the shift stays the same and the
   weekly-off pattern stays consistent (a weekday that is "WO" inside the range must never be a
   working day inside the same range, and vice-versa).
2. Off-days directly after a shift block that fit its weekly-off pattern belong to that block;
   off-days directly before a block that fit its pattern are pulled into it.
3. Days that cannot be expressed (holidays, leave, unknown codes, blank cells, off-days that fit no
   range) are reported as ``uncovered`` and surfaced as warnings; nothing is invented for them.
4. A new row is needed when the shift changes, and after leave (SL, CL, PL, CO ...) or a holiday
   (H, HL ...): those days are never inside a row - e.g. SL on 04/01 ends the row on 03/01 and the
   next row starts on 05/01. Blocks of the *same* shift split only by weekly offs, blank cells or a
   changed weekly-off day are combined into one range. The days inside
   it that differ from what the row states are kept as ``exceptions`` and reported, never hidden.
5. A shift worked on one single day only gets its own one-day row, without the weekly offs around it.
6. The first row of the month starts on the first working day; WO / leave days before it are left out.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from .shift_mapping import ShiftMap, norm_code

# leave (SL, CL, PL, CO ...) and holidays (H, HL ...) are never inside a row: the row ends the day
# before and the next working day starts a new row
CUTTING_KINDS = ("leave", "holiday")

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


@dataclass
class Day:
    d: date
    code: str
    kind: str  # shift | weekly_off | holiday | leave | special | blank | unknown


@dataclass
class DateRange:
    shift: str
    start: date
    end: date
    weekly_off: list[int]  # weekday numbers, Monday = 0
    work_days: int = 0
    off_days: int = 0
    notes: list[str] = field(default_factory=list)
    # days inside the range that differ from what the row says (leave, holiday, a changed weekly off ...)
    exceptions: list[Day] = field(default_factory=list)

    @property
    def weekly_off_names(self) -> list[str]:
        return [DAY_NAMES[i] for i in sorted(self.weekly_off, key=lambda w: (w + 1) % 7)]  # Sunday first


@dataclass
class Segmentation:
    ranges: list[DateRange]
    uncovered: list[Day]
    issues: list[dict[str, str]]


def build_days(dates: list[date], codes: list[str | None], shift_map: ShiftMap) -> list[Day]:
    days: list[Day] = []
    for d, c in zip(dates, codes):
        code = norm_code(c)
        days.append(Day(d, code, shift_map.classify(code)))
    days.sort(key=lambda x: x.d)
    return days


def _consecutive(a: date, b: date) -> bool:
    return b - a == timedelta(days=1)


def segment(days: list[Day]) -> Segmentation:
    n = len(days)
    raw: list[dict[str, Any]] = []
    i = 0
    while i < n:
        while i < n and days[i].kind != "shift":
            i += 1
        if i >= n:
            break
        shift = days[i].code
        start = end = i
        off: set[int] = set()
        work: set[int] = set()
        j = i
        while j < n:
            day = days[j]
            if j > i and not _consecutive(days[j - 1].d, day.d):
                break
            wd = day.d.weekday()
            if day.kind == "weekly_off":
                if wd in work:
                    break
                off.add(wd)
            elif day.kind == "shift" and day.code == shift:
                if wd in off:
                    break
                work.add(wd)
            else:
                break
            end = j
            j += 1
        raw.append({"shift": shift, "s": start, "e": end, "off": off, "work": work})
        i = end + 1

    # pull directly-preceding off-days (not yet covered) into the following range when they fit
    # the first row of the month always starts on the first working day: off / leave days at the start of
    # the month are left out (k == 0 is skipped)
    for k, r in enumerate(raw):
        if k == 0:
            continue
        lower = raw[k - 1]["e"]
        while (r["s"] - 1 > lower and days[r["s"] - 1].kind == "weekly_off"
               and _consecutive(days[r["s"] - 1].d, days[r["s"]].d)
               and days[r["s"] - 1].d.weekday() not in r["work"]):
            r["s"] -= 1
            r["off"].add(days[r["s"]].d.weekday())

    # only a change of shift needs a new row: combine neighbouring blocks of the same shift
    merged: list[dict[str, Any]] = []
    for r in raw:
        prev = merged[-1] if merged else None
        if prev and prev["shift"] == r["shift"] and all(
                _consecutive(days[x].d, days[x + 1].d) for x in range(prev["e"], r["s"])) and not any(
                days[x].kind in CUTTING_KINDS for x in range(prev["e"] + 1, r["s"])):
            prev["e"] = r["e"]
            prev["parts"] += 1
        else:
            merged.append({**r, "parts": 1})

    # a shift worked on one single day (off / leave days around it) is its own one-day row: the
    # weekly offs next to it are not attached, e.g. "WO 3S WO WO 2S..." -> 02/01-02/01 3S
    for r in merged:
        work_idx = [x for x in range(r["s"], r["e"] + 1) if days[x].kind == "shift"]
        if len(work_idx) == 1:
            r["s"] = r["e"] = work_idx[0]
            r["off"] = set()

    covered = [False] * n
    ranges: list[DateRange] = []
    for r in merged:
        for idx in range(r["s"], r["e"] + 1):
            covered[idx] = True
        slice_ = days[r["s"]:r["e"] + 1]
        off_n: dict[int, int] = {}
        work_n: dict[int, int] = {}
        for x in slice_:
            wd = x.d.weekday()
            if x.kind == "weekly_off":
                off_n[wd] = off_n.get(wd, 0) + 1
            elif x.kind == "shift":
                work_n[wd] = work_n.get(wd, 0) + 1
        # the row's weekly offs: weekdays that are mostly off in this range (at most three)
        offs = sorted((wd for wd, c in off_n.items() if c > work_n.get(wd, 0)),
                      key=lambda wd: (-off_n[wd], wd))[:3]
        exceptions = [x for x in slice_
                      if not ((x.kind == "weekly_off" and x.d.weekday() in offs)
                              or (x.kind == "shift" and x.code == r["shift"] and x.d.weekday() not in offs))]
        rng = DateRange(
            shift=r["shift"], start=days[r["s"]].d, end=days[r["e"]].d, weekly_off=sorted(offs),
            work_days=sum(1 for x in slice_ if x.kind == "shift"),
            off_days=sum(1 for x in slice_ if x.kind == "weekly_off"),
            exceptions=exceptions)
        if exceptions:
            rng.notes.append("Same shift continues, kept in one row; roster differs on " + ", ".join(
                f"{x.d:%d/%m} ({x.code or 'blank'})" for x in exceptions[:8])
                + (f" … +{len(exceptions) - 8} more" if len(exceptions) > 8 else ""))
        ranges.append(rng)

    issues: list[dict[str, str]] = []
    for rng in ranges:
        if rng.exceptions:
            issues.append({"level": "info", "message":
                           f"{rng.shift} {rng.start:%d/%m}-{rng.end:%d/%m}: " + rng.notes[-1]})
    uncovered = [d for d, c in zip(days, covered) if not c]
    return Segmentation(ranges, uncovered, issues)


def describe_uncovered(uncovered: list[Day]) -> list[dict[str, str]]:
    """Group uncovered days by kind into human readable issues."""
    out: list[dict[str, str]] = []
    groups: dict[str, list[Day]] = {}
    for d in uncovered:
        groups.setdefault(d.kind, []).append(d)
    labels = {
        "weekly_off": ("info", "weekly-off day(s) that sit outside any shift range (no shift to attach them to)"),
        "holiday": ("warning", "holiday day(s) - RosterData cannot express holidays, left unchanged"),
        "leave": ("warning", "leave day(s) - RosterData cannot express leave, left unchanged"),
        "blank": ("warning", "blank roster cell(s) - no information, left unchanged"),
        "special": ("info", "special-code day(s) (e.g. on duty / training) - left unchanged"),
        "unknown": ("warning", "unrecognised code(s) - add them on the Shift Mapping page"),
        "shift": ("warning", "shift day(s) that could not be placed in a range"),
    }
    for kind, items in groups.items():
        level, label = labels.get(kind, ("warning", "day(s) not covered"))
        dates_txt = ", ".join(x.d.strftime("%d/%m") + (f" ({x.code})" if x.code and kind in ("holiday", "leave", "special", "unknown") else "")
                              for x in items[:8])
        if len(items) > 8:
            dates_txt += f" … +{len(items) - 8} more"
        out.append({"level": level, "message": f"{len(items)} {label}: {dates_txt}"})
    return out
