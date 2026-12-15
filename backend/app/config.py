"""Central configuration.

All filesystem locations are attributes of the mutable ``settings`` object so that tests can
redirect storage into a temporary directory.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent  # backend/


def _env_list(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    """Comma-separated list from the environment, e.g. NOC_CORS_ORIGINS=https://a.vercel.app,https://b.com"""
    value = os.environ.get(name, "").strip()
    if not value:
        return default
    return tuple(v.strip().rstrip("/") for v in value.split(",") if v.strip())


def _env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    return Path(value).expanduser().resolve() if value else default


@dataclass
class Settings:
    app_name: str = "Universal Roster Automation"
    version: str = "2.0.0"

    upload_dir: Path = field(default_factory=lambda: _env_path("NOC_UPLOAD_DIR", BASE_DIR / "uploads"))
    output_dir: Path = field(default_factory=lambda: _env_path("NOC_OUTPUT_DIR", BASE_DIR / "outputs"))
    data_dir: Path = field(default_factory=lambda: _env_path("NOC_DATA_DIR", BASE_DIR / "data"))

    # --- upload limits -------------------------------------------------------------------
    max_upload_bytes: int = int(os.environ.get("NOC_MAX_UPLOAD_MB", "20")) * 1024 * 1024
    max_zip_entries: int = 5000
    max_uncompressed_bytes: int = 300 * 1024 * 1024
    roster_extensions: tuple[str, ...] = (".xlsx", ".xlsm", ".xls")
    # RosterData is modified in place, so only a format OpenPyXL can round-trip is accepted.
    rosterdata_extensions: tuple[str, ...] = (".xlsx",)

    # --- retention -----------------------------------------------------------------------
    upload_ttl_hours: int = 24
    output_retention_days: int = 30

    # --- business rules (sections 19/20 of the specification) -------------------------------
    # NextDayLogout = "Y" ONLY for these shift codes; every other shift leaves it blank.
    night_shift_codes: tuple[str, ...] = ("3S",)
    next_day_logout_value: str = "Y"

    # Browser origins allowed to call the API. Local development defaults; in production set
    # NOC_CORS_ORIGINS to the deployed frontend URL(s), and optionally NOC_CORS_ORIGIN_REGEX
    # (e.g. for preview deployments: ^https://roster-automation-[a-z0-9-]+\.vercel\.app$).
    cors_origins: tuple[str, ...] = field(default_factory=lambda: _env_list("NOC_CORS_ORIGINS", (
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://localhost:3000",
    )))
    cors_origin_regex: str | None = field(default_factory=lambda: os.environ.get("NOC_CORS_ORIGIN_REGEX") or None)

    @property
    def backup_dir(self) -> Path:
        return self.output_dir / "backups"

    @property
    def history_file(self) -> Path:
        return self.data_dir / "history.json"

    @property
    def shift_mapping_file(self) -> Path:
        return self.data_dir / "shift_mapping.json"

    def ensure_dirs(self) -> None:
        for p in (self.upload_dir, self.output_dir, self.backup_dir, self.data_dir):
            p.mkdir(parents=True, exist_ok=True)


settings = Settings()


class AppError(Exception):
    """Error that is reported to the client as a structured JSON response."""

    def __init__(self, message: str, status_code: int = 400, details: list[str] | dict | None = None,
                 code: str = "error"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.details = details
        self.code = code
