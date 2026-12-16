from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import warnings

warnings.filterwarnings("ignore", message="Workbook contains no default style")

from fastapi.testclient import TestClient  # noqa: E402

from app.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.services import history  # noqa: E402
from make_fixtures import PATTERNS, build_roster, build_template  # noqa: E402


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """Isolated storage + API client."""
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "output_dir", tmp_path / "outputs")
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    settings.ensure_dirs()
    # most tests check that only roster employees are written; the general-shift tests switch this on
    history.save_settings({"general_shift_unrostered": False})
    with TestClient(app) as client:
        yield client, tmp_path


class Api:
    """Small helper around the TestClient for the upload -> process flow."""

    def __init__(self, client: TestClient, tmp: Path):
        self.c, self.tmp = client, tmp
        self.rid = self.did = None

    def upload(self, roster: Path, template: Path):
        r = self.c.post("/api/upload/shift-roster", files={"file": (roster.name, roster.read_bytes())})
        assert r.status_code == 200, r.text
        self.rid = r.json()["file_id"]
        r = self.c.post("/api/upload/roster-data", files={"file": (template.name, template.read_bytes())})
        assert r.status_code == 200, r.text
        self.did = r.json()["file_id"]
        return self

    @property
    def body(self):
        return {"roster_file_id": self.rid, "roster_data_file_id": self.did}

    def analyze(self, **extra):
        r = self.c.post("/api/analyze", json={**self.body, **extra})
        assert r.status_code == 200, r.text
        return r.json()

    def match(self, **extra):
        r = self.c.post("/api/match-employees", json={**self.body, **extra})
        assert r.status_code == 200, r.text
        return r.json()

    def accept_suggestions(self):
        m = self.match()
        return {x["roster_key"]: x["candidates"][0]["employee_key"] for x in m["matches"] if x["status"] == "suggested"}

    def preview(self, **extra):
        r = self.c.post("/api/preview", json={**self.body, **extra})
        assert r.status_code == 200, r.text
        return r.json()

    def process(self, preview=None, **extra):
        preview = preview or self.preview(**extra)
        r = self.c.post("/api/process", json={**self.body, **extra, "approved": True,
                                              "plan_hash": preview["plan"]["plan_hash"]})
        return r


@pytest.fixture()
def api(env):
    client, tmp = env
    return Api(client, tmp)


@pytest.fixture()
def standard_files(tmp_path):
    """Roster with 5 employees + a template with 8 employees (3 of them not on the roster)."""
    roster = build_roster(tmp_path / "roster.xlsx", {
        "Alice Archer": PATTERNS["alice"], "Bob Baker": PATTERNS["bob"], "Carol Clark": PATTERNS["carol"],
        "Dave Dunn": PATTERNS["dave"], "Zed Zebra": PATTERNS["alice"]})
    names = ["Xavier Xander", "Alice Archer", "Yolanda Yates", "Bob Baker", "Carol Clark", "Dave Dunn",
             "Walter White", "Victor Vale"]
    template = build_template(tmp_path / "RosterData.xlsx", [(str(100 + i), n) for i, n in enumerate(names)])
    return roster, template
