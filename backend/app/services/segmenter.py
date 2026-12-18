"""Turn one employee's day-by-day roster codes into RosterData date ranges.

A RosterData row describes a *date range* with one shift (login / logout time). Rules (never
inventing dates):

1. A row covers only consecutive working days with the *same* shift code.
2. Any other day - weekly off (WO), comp off (CO), leave (PL / CL / SL ...), holiday (HL / H), blank or
   unknown cells - is never written: it ends the current row, and the next working day starts a new
   row. So "2S 05-09, WO 10-11, 2S 12-16" gives two rows, 05/01-09/01 and 12/01-16/01.
3. A change of shift also starts a new row.
4. Weekly offs are not calculated: the Weekly Off columns are left blank because every row holds
   working days only.
5. Days that are not written are reported as ``uncovered`` (leave, holidays, blanks and unknown codes
   are listed so nothing is hidden).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from .shift_mapping import ShiftMap, norm_code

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
    covered = [False] * n
    ranges: list[DateRange] = []
    i = 0
    while i < n:
        if days[i].kind != "shift":
            i += 1
            continue
        shift = days[i].code
        j = i
        while (j + 1 < n and days[j + 1].kind == "shift" and days[j + 1].code == shift
               and _consecutive(days[j].d, days[j + 1].d)):
            j += 1
        for idx in range(i, j + 1):
            covered[idx] = True
        ranges.append(DateRange(shift=shift, start=days[i].d, end=days[j].d, weekly_off=[],
                                work_days=j - i + 1, off_days=0))
        i = j + 1
    uncovered = [d for d, c in zip(days, covered) if not c]
    return Segmentation(ranges, uncovered, [])


def describe_uncovered(uncovered: list[Day]) -> list[dict[str, str]]:
    """Group uncovered days by kind into human readable issues."""
    out: list[dict[str, str]] = []
    groups: dict[str, list[Day]] = {}
    for d in uncovered:
        if d.kind == "weekly_off":   # weekly offs are simply skipped, nothing to report
            continue
        groups.setdefault(d.kind, []).append(d)
    labels = {
        "holiday": ("info", "holiday day(s) - skipped, no row written for them"),
        "leave": ("info", "leave / comp-off day(s) - skipped, no row written for them"),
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
