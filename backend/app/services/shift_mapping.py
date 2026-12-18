"""Configurable shift-code mapping (administrator editable, persisted as JSON).

Every code in the NOC roster is classified as one of:

* ``shift``       - a working shift; may carry login / logout times
* ``weekly_off``  - becomes a *Weekly Off* weekday in RosterData
* ``holiday``     - public holiday (cannot be expressed in RosterData, flagged for review)
* ``leave``       - leave codes (cannot be expressed in RosterData, flagged for review)

Login / logout times are never guessed. A shift code without times is reported as a missing
time mapping and the employees using it are blocked from updating until the mapping is supplied.
"""
from __future__ import annotations

import json
import re
from typing import Any

from ..config import AppError, settings

TYPES = ("shift", "weekly_off", "holiday", "leave", "special")
_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_SHIFT_LIKE = re.compile(r"^(\d+S|S\d+|SHIFT\d+|\d+(ST|ND|RD|TH)SHIFT)$", re.IGNORECASE)

# Generic vocabulary used only for codes that are NOT in the saved mapping. It classifies the code (so that
# e.g. "OFF" is treated as a weekly off) but never supplies a login/logout time: a working-shift code
# without a time from the saved mapping or from the roster's own legend is flagged for review.
BUILTIN_TYPES: dict[str, str] = {
    **{c: "weekly_off" for c in ("WO", "W/O", "W.O", "WOFF", "OFF", "WEEKOFF", "WEEKLYOFF", "RO", "REST",
                                 "RESTDAY", "DAYOFF", "OFFDAY")},
    **{c: "holiday" for c in ("H", "HL", "HOL", "HOLIDAY", "PH", "GH", "NH", "FH", "OH", "PUBLICHOLIDAY",
                              "GENERALHOLIDAY")},
    **{c: "leave" for c in ("L", "LV", "LEAVE", "CL", "SL", "PL", "EL", "AL", "ML", "CO", "COFF", "C/O",
                            "COMPOFF", "LOP", "LWP", "PTO", "VL", "ABSENT", "AB")},
    **{c: "special" for c in ("OD", "ONDUTY", "TRN", "TRAINING", "WFH", "BT", "TRAVEL", "NA", "N/A")},
    **{c: "shift" for c in ("DAY", "NIGHT", "GENERAL", "GEN", "MORNING", "EVENING", "AFTERNOON", "MID",
                            "MIDDAY", "FIRST", "SECOND", "THIRD")},
}

# Seed values. The three shift timings were supplied by the business owner for this deployment and
# can be changed at any time on the Shift Mapping page.
DEFAULT_CODES: list[dict[str, Any]] = [
    {"code": "1S", "type": "shift", "login": "06:30", "logout": "15:30", "description": "Morning shift"},
    {"code": "2S", "type": "shift", "login": "13:30", "logout": "22:30", "description": "General / afternoon shift"},
    {"code": "3S", "type": "shift", "login": "22:00", "logout": "07:00", "description": "Night shift (next-day logout)"},
    {"code": "WO", "type": "weekly_off", "login": None, "logout": None, "description": "Weekly off"},
    {"code": "H", "type": "holiday", "login": None, "logout": None, "description": "Holiday"},
    {"code": "CL", "type": "leave", "login": None, "logout": None, "description": "Casual leave"},
    {"code": "SL", "type": "leave", "login": None, "logout": None, "description": "Sick leave"},
    {"code": "PL", "type": "leave", "login": None, "logout": None, "description": "Paid leave"},
    {"code": "CO", "type": "leave", "login": None, "logout": None, "description": "Compensatory off"},
]


def norm_code(value: object) -> str:
    return "" if value is None else re.sub(r"\s+", "", str(value)).upper()


def load_codes() -> list[dict[str, Any]]:
    settings.ensure_dirs()
    path = settings.shift_mapping_file
    if not path.exists():
        save_codes(DEFAULT_CODES)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data["codes"]
    except (OSError, ValueError, KeyError):
        save_codes(DEFAULT_CODES)
        return [dict(c) for c in DEFAULT_CODES]


def validate_codes(codes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    seen: set[str] = set()
    errors: list[str] = []
    for i, raw in enumerate(codes, start=1):
        code = norm_code(raw.get("code"))
        ctype = str(raw.get("type") or "shift").strip().lower()
        login = (raw.get("login") or "").strip() or None
        logout = (raw.get("logout") or "").strip() or None
        if not code:
            errors.append(f"Row {i}: shift code is required")
            continue
        if code in seen:
            errors.append(f"Row {i}: duplicate code '{code}'")
            continue
        seen.add(code)
        if ctype not in TYPES:
            errors.append(f"{code}: type must be one of {', '.join(TYPES)}")
            continue
        for label, val in (("login", login), ("logout", logout)):
            if val and not _TIME_RE.match(val):
                errors.append(f"{code}: {label} time '{val}' must be HH:mm (24-hour)")
        if (login is None) != (logout is None):
            errors.append(f"{code}: provide both login and logout time, or neither")
        if ctype != "shift":
            login = logout = None
        if login:
            h, m = login.split(":")
            login = f"{int(h):02d}:{m}"
        if logout:
            h, m = logout.split(":")
            logout = f"{int(h):02d}:{m}"
        cleaned.append({"code": code, "type": ctype, "login": login, "logout": logout,
                        "description": str(raw.get("description") or "").strip()})
    if errors:
        raise AppError("Shift mapping is invalid.", 422, details=errors, code="invalid_mapping")
    return cleaned


def save_codes(codes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned = validate_codes(codes)
    settings.ensure_dirs()
    settings.shift_mapping_file.write_text(json.dumps({"codes": cleaned}, indent=2), encoding="utf-8")
    return cleaned


def crosses_midnight(login: str | None, logout: str | None) -> bool:
    """True when the logout time is on the next calendar day (e.g. 21:30 -> 07:00)."""
    if not login or not logout:
        return False
    return logout <= login


class ShiftMap:
    """Lookup built from the stored (administrator-confirmed) mapping, optionally completed with the
    shift timings written in the uploaded roster itself (``legend``).

    Priority: saved mapping > roster legend > built-in vocabulary (type only, never a time).
    """

    def __init__(self, codes: list[dict[str, Any]] | None = None,
                 legend: dict[str, dict[str, str]] | None = None,
                 rules: dict[str, Any] | None = None):
        self.codes = codes if codes is not None else load_codes()
        self._by_code = {norm_code(c["code"]): c for c in self.codes}
        self.legend = {norm_code(k): v for k, v in (legend or {}).items()}
        self.rules = rules or {}

    def classify(self, value: object) -> str:
        """Return shift | weekly_off | holiday | leave | special | blank | unknown."""
        code = norm_code(value)
        if not code:
            return "blank"
        entry = self._by_code.get(code)
        if entry:
            return entry["type"]
        if code in self.legend:
            return "shift"          # the roster itself defines a time for it
        builtin = BUILTIN_TYPES.get(code)
        if builtin:
            return builtin
        if _SHIFT_LIKE.match(code):
            return "shift"  # looks like 1S/2S/.. but has no mapping -> missing time mapping
        return "unknown"

    def source(self, value: object) -> str:
        """Where the classification / time comes from: saved | roster legend | built-in | pattern | none."""
        code = norm_code(value)
        entry = self._by_code.get(code)
        if entry and (entry["type"] != "shift" or entry.get("login")):
            return "saved"
        if code in self.legend:
            return "roster legend"
        if entry:
            return "saved"
        if code in BUILTIN_TYPES:
            return "built-in"
        if _SHIFT_LIKE.match(code):
            return "pattern"
        return "none"

    def times(self, value: object) -> tuple[str, str] | None:
        code = norm_code(value)
        entry = self._by_code.get(code)
        if entry and entry.get("login") and entry.get("logout"):
            return entry["login"], entry["logout"]
        if entry and entry["type"] != "shift":
            return None
        leg = self.legend.get(code)
        if leg:
            return leg["login"], leg["logout"]
        return None

    def legend_conflicts(self) -> list[dict[str, str]]:
        """Codes whose saved times differ from the times written in the roster's legend."""
        out = []
        for code, leg in self.legend.items():
            entry = self._by_code.get(code)
            if entry and entry["type"] == "shift" and entry.get("login") and \
                    (entry["login"], entry["logout"]) != (leg["login"], leg["logout"]):
                out.append({"code": code, "saved_login": entry["login"], "saved_logout": entry["logout"],
                            "roster_login": leg["login"], "roster_logout": leg["logout"]})
        return out

    def description(self, value: object) -> str:
        entry = self._by_code.get(norm_code(value))
        return (entry or {}).get("description", "") if entry else ""

    def code_for_times(self, login: str | None, logout: str | None) -> str | None:
        for entry in self.codes:
            if entry["type"] == "shift" and entry.get("login") == login and entry.get("logout") == logout:
                return entry["code"]
        return None

    def next_day_logout(self, value: object) -> bool:
        """Configurable NextDayLogout rule. Default: the shift's logout time is on the next day."""
        rule = self.rules.get("next_day_logout_rule", "crosses_midnight")
        if rule == "codes":
            night = self.rules.get("night_shift_codes") or list(settings.night_shift_codes)
            return norm_code(value) in {norm_code(c) for c in night}
        t = self.times(value)
        return bool(t) and crosses_midnight(*t)

    @staticmethod
    def is_night(value: object) -> bool:
        return norm_code(value) in {c.upper() for c in settings.night_shift_codes}
