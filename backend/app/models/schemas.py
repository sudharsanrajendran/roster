"""Request models of the REST API."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class AnalyzeRequest(BaseModel):
    roster_file_id: str
    roster_data_file_id: str
    # further team rosters processed together with roster_file_id (e.g. NOC + AWS + Zscaler)
    roster_file_ids: list[str] | None = Field(default=None, max_length=20)
    # per-sheet overrides: {"Jan": {"header_row": 3, "name_col": 1, "first_date_col": 2, "last_date_col": 32,
    #                               "month": 1, "year": 2027, "include": true}}
    roster_mapping: dict[str, dict[str, Any]] | None = None
    # {"sheet": "Sheet0", "header_row": 2, "columns": {"employee_name": 2, ...}}
    rosterdata_mapping: dict[str, Any] | None = None
    # per-file sheet overrides for any roster: {file_id: {sheet: {...}}}
    roster_mappings: dict[str, dict[str, dict[str, Any]]] | None = None


class NextMonthRequest(BaseModel):
    # the uploaded team rosters; each one gives its own next-month roster file
    roster_file_ids: list[str] = Field(min_length=1, max_length=20)


class MatchRequest(AnalyzeRequest):
    # roster key -> RosterData employee key, or "__ignore__"
    manual_matches: dict[str, str] | None = None


class PreviewRequest(MatchRequest):
    selected_keys: list[str] | None = Field(default=None, description="roster keys to update; null = all ready")
    allow_row_insertion: bool = False


class ProcessRequest(PreviewRequest):
    approved: bool = False
    plan_hash: str | None = None


class ShiftCode(BaseModel):
    code: str
    type: str = "shift"
    login: str | None = None
    logout: str | None = None
    description: str = ""


class ShiftMappingRequest(BaseModel):
    codes: list[ShiftCode]


class SettingsRequest(BaseModel):
    upload_ttl_hours: int | None = None
    output_retention_days: int | None = None
    default_allow_row_insertion: bool | None = None
    auto_insert_rows: bool | None = None
    next_day_logout_rule: str | None = None
    night_shift_codes: list[str] | None = None
    next_day_logout_value: str | None = None


class AutoRunRequest(MatchRequest):
    """One-click 'Analyze & Update Roster'. Only the two file ids are required; everything else is
    detected automatically (mapping fields are only sent after the user confirmed a layout visually)."""
    selected_keys: list[str] | None = None
    allow_row_insertion: bool | None = None   # None = use the 'auto_insert_rows' setting


class EmployeeMappingRequest(BaseModel):
    roster_name: str
    employee_no: str | None = None
    employee_name: str


class EmployeeMappingUpdate(BaseModel):
    roster_name: str | None = None
    employee_no: str | None = None
    employee_name: str | None = None
