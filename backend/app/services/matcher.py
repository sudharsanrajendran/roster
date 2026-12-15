"""Employee matching between the NOC roster and RosterData.

Safety first (specification section 6):

* names are compared after trimming, case-folding and removing punctuation;
* only an **exact, unique** normalised match is applied automatically;
* partial / fuzzy candidates ("Kiran" vs "Kiran Testaraja") are only *suggestions* that the user must
  confirm;
* a name that matches more than one RosterData employee, or that occurs more than once in the
  roster, is ``ambiguous`` and is never matched automatically;
* the user can always match manually (or ignore an employee).
"""
from __future__ import annotations

from typing import Any

from ..utils.normalize import name_tokens, norm_name, similarity

IGNORE = "__ignore__"
FUZZY_THRESHOLD = 0.84
MATCHED_STATUSES = ("matched", "manual", "saved")


def _candidates(roster_name: str, rd_employees: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rn = norm_name(roster_name)
    rtok = set(name_tokens(roster_name))
    out: dict[str, dict[str, Any]] = {}
    for e in rd_employees:
        en = norm_name(e["name"])
        etok = set(name_tokens(e["name"]))
        score = 0.0
        reason = ""
        if rn and rn == en:
            score, reason = 1.0, "Exact name match"
        elif rtok and etok and (rtok <= etok or etok <= rtok) and min(len(rtok), len(etok)) >= 1 \
                and len(next(iter(sorted(rtok & etok, key=len, reverse=True)), "")) >= 3:
            score, reason = 0.9, "All words of one name appear in the other"
        else:
            ratio = similarity(rn, en)
            # token-wise fuzzy: every roster word has a close counterpart
            tok_scores = [max((similarity(t, u) for u in etok), default=0) for t in rtok]
            tok = min(tok_scores) if tok_scores else 0
            best = max(ratio, tok if len(rtok) > 1 and len(etok) >= len(rtok) else 0)
            if best >= FUZZY_THRESHOLD and (len(rtok) == len(etok) or ratio >= 0.9):
                score, reason = round(best, 2), "Similar spelling"
        if score:
            out[e["key"]] = {"employee_key": e["key"], "employee_no": e["employee_no"], "name": e["name"],
                             "score": score, "reason": reason, "rows": [r["row"] for r in e["rows"]]}
    return sorted(out.values(), key=lambda x: (-x["score"], x["name"]))[:5]


def match_employees(roster_employees: list[dict[str, Any]], rd_employees: list[dict[str, Any]],
                    manual: dict[str, str] | None = None,
                    saved: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """Return {"matches": [...], "summary": {...}, "unmatched_rosterdata": [...]}.

    ``roster_employees`` items need ``key`` and ``name`` (optionally ``_emp_id``); ``rd_employees`` items
    come from the RosterData inspector. ``manual`` maps roster key -> RosterData employee key (or IGNORE).
    ``saved`` maps normalised roster name -> previously approved match (see employee_mappings).

    Order: manual choice > exact employee id > previously approved match > exact unique name > suggestions.
    """
    from .employee_mappings import norm_no, resolve  # local import: avoids a cycle at import time

    manual = manual or {}
    saved = saved or {}
    rd_by_key = {e["key"]: e for e in rd_employees}
    by_norm: dict[str, list[dict[str, Any]]] = {}
    by_no: dict[str, list[dict[str, Any]]] = {}
    for e in rd_employees:
        by_norm.setdefault(norm_name(e["name"]), []).append(e)
        if norm_no(e.get("employee_no")):
            by_no.setdefault(norm_no(e.get("employee_no")), []).append(e)

    matches: list[dict[str, Any]] = []
    claimed: dict[str, list[str]] = {}
    for emp in roster_employees:
        rk, rname = emp["key"], emp["name"]
        entry: dict[str, Any] = {"roster_key": rk, "roster_name": rname, "status": "not_found",
                                 "matched": None, "candidates": [], "message": ""}
        cands = _candidates(rname, rd_employees)
        entry["candidates"] = [c for c in cands if c["score"] < 1.0] if emp.get("duplicate") else cands
        id_hits = by_no.get(norm_no(emp.get("_emp_id")), []) if emp.get("_emp_id") else []
        if emp.get("multi_team") and not emp.get("_ids_complete", True):
            id_hits = []    # the id is only known from one team's roster - confirm the combined person
        # a name found in several team rosters, or used by different people in different rosters, is never
        # matched by name alone: it needs the employee ID or the user's confirmation
        cross_team = bool(emp.get("multi_team") or emp.get("name_clash"))
        prev = saved.get(norm_name(rname)) if not (emp.get("duplicate") or cross_team) else None
        prev_target = resolve(prev, rd_employees) if prev else None
        if rk in manual:
            target = manual[rk]
            if target == IGNORE:
                entry.update(status="ignored", message="Ignored by the user")
            elif target in rd_by_key:
                e = rd_by_key[target]
                entry.update(status="manual", matched=_brief(e), message="Matched manually")
            else:
                entry.update(status="not_found", message="Manual match refers to an unknown RosterData employee")
        elif len(id_hits) == 1:
            entry.update(status="matched", matched=_brief(id_hits[0]), message="Employee ID match")
        elif prev_target is not None:
            entry.update(status="saved", matched=_brief(prev_target), message="Previously approved match")
        elif emp.get("duplicate"):
            entry.update(status="ambiguous",
                         message="This name appears more than once in the roster - match it manually")
        elif emp.get("name_clash"):
            entry.update(status="ambiguous", message=(
                f"Another person with this name (different employee ID) is in another team roster - "
                f"choose the right RosterData employee for the {emp.get('team') or 'this'} roster"))
        elif emp.get("multi_team"):
            exact = by_norm.get(norm_name(rname), [])
            entry.update(status="suggested" if len(exact) == 1 else "ambiguous", message=(
                f"Appears in more than one team roster ({emp.get('team')}) - confirm this is one person "
                "(their days were combined)"))
        else:
            exact = by_norm.get(norm_name(rname), [])
            if len(exact) == 1:
                entry.update(status="matched", matched=_brief(exact[0]), message="Exact name match")
            elif len(exact) > 1:
                entry.update(status="ambiguous", candidates=[
                    {"employee_key": e["key"], "employee_no": e["employee_no"], "name": e["name"], "score": 1.0,
                     "reason": "Duplicate name in RosterData", "rows": [r["row"] for r in e["rows"]]}
                    for e in exact],
                    message="The name occurs for several different employees in RosterData")
            elif cands:
                status = "suggested" if len(cands) == 1 else "ambiguous"
                entry.update(status=status, message=(
                    "Closest RosterData name needs your confirmation" if status == "suggested"
                    else "Several RosterData employees look similar - choose one"))
            else:
                entry.update(status="not_found", message="No employee with this name exists in RosterData")
        if entry["matched"]:
            claimed.setdefault(entry["matched"]["employee_key"], []).append(rk)
        matches.append(entry)

    # one RosterData employee must not be claimed by two roster employees
    for ekey, rks in claimed.items():
        if len(rks) > 1:
            for m in matches:
                if m["roster_key"] in rks:
                    m["status"] = "ambiguous"
                    m["message"] = "Another roster employee is matched to the same RosterData employee"
                    m["matched"] = None

    matched_keys = {m["matched"]["employee_key"] for m in matches if m["matched"]}
    summary = {
        "total": len(matches),
        "matched": sum(1 for m in matches if m["status"] in MATCHED_STATUSES),
        "saved": sum(1 for m in matches if m["status"] == "saved"),
        "suggested": sum(1 for m in matches if m["status"] == "suggested"),
        "ambiguous": sum(1 for m in matches if m["status"] == "ambiguous"),
        "not_found": sum(1 for m in matches if m["status"] == "not_found"),
        "ignored": sum(1 for m in matches if m["status"] == "ignored"),
    }
    return {
        "matches": matches,
        "summary": summary,
        "rosterdata_employees": [{"employee_key": e["key"], "employee_no": e["employee_no"], "name": e["name"],
                                  "rows": [r["row"] for r in e["rows"]], "matched": e["key"] in matched_keys}
                                 for e in rd_employees],
    }


def _brief(e: dict[str, Any]) -> dict[str, Any]:
    return {"employee_key": e["key"], "employee_no": e["employee_no"], "name": e["name"],
            "rows": [r["row"] for r in e["rows"]]}
