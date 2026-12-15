"""Upload module: validation, security, limits."""
from __future__ import annotations

import io
import shutil
import zipfile

import pytest

from app.config import settings
from make_fixtures import build_roster, build_template


def _post(client, kind, name, data):
    return client.post(f"/api/upload/{kind}", files={"file": (name, data)})


def test_health(env):
    client, _ = env
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_valid_uploads_return_metadata(api, standard_files):
    roster, template = standard_files
    api.upload(roster, template)
    r = api.c.post("/api/upload/shift-roster", files={"file": ("r.xlsx", roster.read_bytes())}).json()
    assert r["filename"] == "r.xlsx" and r["size"] == roster.stat().st_size and r["sheets"] == ["Jan"]
    assert len(r["file_id"]) == 32
    # stored under a random id, never under the client name
    assert not any("r.xlsx" in p.name for p in settings.upload_dir.iterdir())


@pytest.mark.parametrize("name", ["data.csv", "notes.txt", "macro.exe", "sheet", "a.xlsx.exe"])
def test_rejects_wrong_extensions(env, name):
    client, _ = env
    r = _post(client, "shift-roster", name, b"PK\x03\x04junk")
    assert r.status_code == 415 and "Unsupported file type" in r.json()["message"]


def test_rejects_fake_xlsx_content(env):
    client, _ = env
    r = _post(client, "shift-roster", "fake.xlsx", b"this is just text, not a workbook")
    assert r.status_code == 422 and "not a genuine" in r.json()["message"]


def test_rejects_corrupt_zip_named_xlsx(env):
    client, _ = env
    r = _post(client, "roster-data", "bad.xlsx", b"PK\x03\x04" + b"\x00" * 50)
    assert r.status_code == 422


def test_rejects_empty_file(env):
    client, _ = env
    assert _post(client, "shift-roster", "e.xlsx", b"").status_code == 422


def test_rejects_oversized(env, monkeypatch, standard_files):
    client, _ = env
    monkeypatch.setattr(settings, "max_upload_bytes", 1000)
    r = _post(client, "shift-roster", "big.xlsx", standard_files[0].read_bytes())
    assert r.status_code == 413 and not list(settings.upload_dir.iterdir())  # nothing left behind


def test_rosterdata_must_be_xlsx(env, tmp_path):
    client, _ = env
    for ext in (".xls", ".xlsm"):
        r = _post(client, "roster-data", f"RosterData{ext}", b"x")
        assert r.status_code == 415 and "original template" in r.json()["message"]


def test_rosterdata_with_unpreservable_features_is_refused(env, standard_files, tmp_path):
    """Pictures / charts cannot be round-tripped, so the app must stop instead of changing the file."""
    client, _ = env
    _, template = standard_files
    bad = tmp_path / "with_media.xlsx"
    with zipfile.ZipFile(template) as zi, zipfile.ZipFile(bad, "w", zipfile.ZIP_DEFLATED) as zo:
        for item in zi.infolist():
            zo.writestr(item, zi.read(item.filename))
        zo.writestr("xl/media/image1.png", b"\x89PNG\r\n\x1a\n")
    r = _post(client, "roster-data", bad.name, bad.read_bytes())
    assert r.status_code == 422
    body = r.json()
    assert body["error"] == "formatting_not_guaranteed" and "embedded pictures" in body["details"]
    assert not list(settings.upload_dir.glob("*.xlsx"))


def test_zip_with_path_traversal_is_refused(env, standard_files, tmp_path):
    client, _ = env
    evil = tmp_path / "evil.xlsx"
    with zipfile.ZipFile(standard_files[0]) as zi, zipfile.ZipFile(evil, "w") as zo:
        for item in zi.infolist():
            zo.writestr(item, zi.read(item.filename))
        zo.writestr("../../outside.txt", b"x")
    r = _post(client, "shift-roster", "evil.xlsx", evil.read_bytes())
    assert r.status_code == 422 and r.json()["error"] == "unsafe_workbook"


def test_filename_is_sanitised(env, standard_files):
    client, _ = env
    r = _post(client, "shift-roster", "../../etc/pass<wd>.xlsx", standard_files[0].read_bytes())
    assert r.status_code == 200
    assert "/" not in r.json()["filename"] and "<" not in r.json()["filename"]


def test_unknown_and_malformed_ids(api, standard_files):
    api.upload(*standard_files)
    # (percent-encoded so the HTTP client cannot normalise the traversal away before it reaches the API)
    for bad in ("..%2F..%2Fetc%2Fpasswd", "%2e%2e%2f%2e%2e%2fetc%2fpasswd", "ZZZ", "a" * 31, "A" * 32):
        r = api.c.get(f"/api/download/{bad}")
        assert r.status_code in (400, 404)
    r = api.c.post("/api/analyze", json={"roster_file_id": "../x", "roster_data_file_id": api.did})
    assert r.status_code == 400


def test_uploads_are_not_downloadable(api, standard_files):
    api.upload(*standard_files)
    assert api.c.get(f"/api/download/{api.rid}").status_code == 404
    assert api.c.get(f"/api/download/{api.did}").status_code == 404


def test_wrong_kind_is_detected(api, standard_files):
    api.upload(*standard_files)
    r = api.c.post("/api/analyze", json={"roster_file_id": api.did, "roster_data_file_id": api.rid})
    assert r.status_code == 400 and r.json()["error"] == "wrong_kind"


def test_delete_upload(api, standard_files):
    api.upload(*standard_files)
    assert api.c.delete(f"/api/upload/{api.rid}").json() == {"deleted": True}
    assert api.c.post("/api/analyze", json=api.body).status_code == 404


@pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice not installed")
def test_legacy_xls_roster_is_converted(env, standard_files, tmp_path):
    import subprocess
    client, _ = env
    subprocess.run(["soffice", f"-env:UserInstallation=file://{tmp_path}/lo", "--headless", "--convert-to", "xls",
                    "--outdir", str(tmp_path / "xls"), str(standard_files[0])], check=True, capture_output=True, timeout=120)
    xls = tmp_path / "xls" / "roster.xls"
    r = _post(client, "shift-roster", "roster.xls", xls.read_bytes())
    assert r.status_code == 200, r.text
    assert "Converted from legacy .xls for reading" in r.json()["warnings"]
    t = _post(client, "roster-data", "t.xlsx", standard_files[1].read_bytes()).json()["file_id"]
    a = client.post("/api/analyze", json={"roster_file_id": r.json()["file_id"], "roster_data_file_id": t}).json()
    assert a["roster"]["employee_count"] == 5


def test_stale_cleanup(env, standard_files):
    import os
    import time
    from app.utils.files import cleanup_stale
    client, _ = env
    _post(client, "shift-roster", "r.xlsx", standard_files[0].read_bytes())
    old = time.time() - 48 * 3600
    for p in settings.upload_dir.iterdir():
        os.utime(p, (old, old))
    assert cleanup_stale()["uploads"] == 2          # data file + metadata
    assert not list(settings.upload_dir.iterdir())


def test_spa_fallback_cannot_read_files_outside_the_build(env):
    """When the React build is served by FastAPI, path traversal must never leak server files."""
    from pathlib import Path
    from app.main import _dist
    if not Path(_dist).exists():
        import pytest
        pytest.skip("frontend/dist not built")
    client, _ = env
    for path in ("/%2e%2e/%2e%2e/etc/passwd", "/..%2f..%2f..%2fetc/passwd", "/assets/..%2f..%2f..%2f..%2fetc%2fpasswd",
                 "/api/unknown", "/api/../etc/passwd"):
        r = client.get(path)
        assert "root:" not in r.text, path
    assert client.get("/api/unknown").status_code == 404
