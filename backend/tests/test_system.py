"""Shift mapping, settings, history and health endpoints."""
from __future__ import annotations


def test_default_shift_mapping_is_seeded_and_editable(env):
    client, _ = env
    codes = {c["code"]: c for c in client.get("/api/shift-mapping").json()["codes"]}
    assert (codes["1S"]["login"], codes["1S"]["logout"]) == ("06:00", "15:30")
    assert (codes["2S"]["login"], codes["2S"]["logout"]) == ("13:30", "22:30")
    assert (codes["3S"]["login"], codes["3S"]["logout"]) == ("21:30", "07:00")
    assert codes["WO"]["type"] == "weekly_off"
    new = [{"code": "1s", "type": "shift", "login": "7:00", "logout": "16:00", "description": "Early"},
           {"code": "WO", "type": "weekly_off", "description": ""}]
    saved = client.put("/api/shift-mapping", json={"codes": new}).json()["codes"]
    assert saved[0] == {"code": "1S", "type": "shift", "login": "07:00", "logout": "16:00", "description": "Early"}
    assert [c["code"] for c in client.get("/api/shift-mapping").json()["codes"]] == ["1S", "WO"]  # persisted


def test_invalid_shift_mapping_is_rejected(env):
    client, _ = env
    bad = [{"code": "1S", "type": "shift", "login": "25:00", "logout": "15:30"},
           {"code": "1S", "type": "shift", "login": "06:00", "logout": "15:30"},
           {"code": "9S", "type": "shift", "login": "06:00"},
           {"code": "X", "type": "banana"},
           {"code": "", "type": "shift"}]
    r = client.put("/api/shift-mapping", json={"codes": bad})
    assert r.status_code == 422
    details = " | ".join(r.json()["details"])
    for needle in ("HH:mm", "duplicate", "both login and logout", "type must be", "code is required"):
        assert needle in details
    # the stored mapping is unchanged
    assert {c["code"] for c in client.get("/api/shift-mapping").json()["codes"]} >= {"1S", "2S", "3S"}


def test_settings_roundtrip_and_validation(env):
    client, _ = env
    s = client.get("/api/settings").json()
    assert s["readonly"]["night_shift_codes"] == ["3S"] and s["readonly"]["rosterdata_extensions"] == [".xlsx"]
    # default rule: decided from the shift times (logout on the next day), not from a fixed code
    assert any("NextDayLogout = Y for shifts whose logout time is on the next day" in r for r in s["readonly"]["rules"])
    assert s["editable"]["next_day_logout_rule"] == "crosses_midnight" and s["editable"]["auto_insert_rows"] is True
    ok = client.put("/api/settings", json={"output_retention_days": 10, "default_allow_row_insertion": True}).json()
    assert ok["editable"]["output_retention_days"] == 10 and ok["editable"]["default_allow_row_insertion"] is True
    assert client.get("/api/settings").json()["editable"]["output_retention_days"] == 10
    assert client.put("/api/settings", json={"upload_ttl_hours": 0}).status_code == 422
    # company-specific rule: decide by shift codes
    r = client.put("/api/settings", json={"next_day_logout_rule": "codes", "night_shift_codes": ["n", "3s"]}).json()
    assert r["editable"]["night_shift_codes"] == ["N", "3S"]
    assert any("only for shift codes N, 3S" in x for x in client.get("/api/settings").json()["readonly"]["rules"])
    assert client.put("/api/settings", json={"next_day_logout_rule": "bogus"}).status_code == 422
    assert client.put("/api/settings", json={"night_shift_codes": []}).status_code == 422   # rule 'codes' needs codes
    client.put("/api/settings", json={"next_day_logout_rule": "crosses_midnight", "night_shift_codes": ["3S"]})


def test_history_empty_then_cleanup_endpoint(env):
    client, _ = env
    h = client.get("/api/history").json()
    assert h["items"] == [] and h["stats"]["runs"] == 0 and h["stats"]["last"] is None
    assert client.post("/api/maintenance/cleanup").json() == {"uploads": 0, "outputs": 0}


def test_validation_errors_are_structured(env):
    client, _ = env
    r = client.post("/api/analyze", json={"roster_file_id": "x"})
    assert r.status_code == 422 and r.json()["error"] == "invalid_request" and r.json()["details"]
