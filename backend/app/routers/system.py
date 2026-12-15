from __future__ import annotations

import shutil
import time
from datetime import datetime, timezone

from fastapi import APIRouter

from ..config import settings
from ..models.schemas import EmployeeMappingRequest, EmployeeMappingUpdate, SettingsRequest, ShiftMappingRequest
from ..services import employee_mappings, history, shift_mapping
from ..utils.files import cleanup_stale

router = APIRouter(prefix="/api", tags=["system"])
_started = time.time()


@router.get("/health")
def health():
    settings.ensure_dirs()
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": settings.version,
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "uptime_seconds": int(time.time() - _started),
        "storage_writable": all(p.exists() for p in (settings.upload_dir, settings.output_dir)),
        "xls_conversion": bool(shutil.which("soffice") or shutil.which("libreoffice")),
    }


@router.get("/history")
def get_history(limit: int = 100):
    return {"items": history.list_records(max(1, min(limit, 500))), "stats": history.stats()}


@router.get("/shift-mapping")
def get_shift_mapping():
    return {"codes": shift_mapping.load_codes(), "types": list(shift_mapping.TYPES)}


@router.put("/shift-mapping")
def put_shift_mapping(req: ShiftMappingRequest):
    saved = shift_mapping.save_codes([c.model_dump() for c in req.codes])
    return {"codes": saved, "types": list(shift_mapping.TYPES)}


@router.get("/settings")
def get_settings():
    return {
        "editable": history.load_settings(),
        "readonly": {
            "max_upload_mb": settings.max_upload_bytes // (1024 * 1024),
            "roster_extensions": list(settings.roster_extensions),
            "rosterdata_extensions": list(settings.rosterdata_extensions),
            "night_shift_codes": list(settings.night_shift_codes),
            "next_day_logout_rules": list(history.NEXT_DAY_RULES),
            "rules": [
                "Login No Show is always left blank for updated records.",
                "Logout No Show is always left blank for updated records.",
                _next_day_rule_text(),
                "Only confirmed matching employees from the uploaded roster are ever modified.",
                "The original RosterData formatting is preserved; output is saved as a separate file.",
            ],
        },
    }


def _next_day_rule_text() -> str:
    cfg = history.business_rules()
    if cfg["next_day_logout_rule"] == "codes":
        return (f"NextDayLogout = {cfg['next_day_logout_value']} only for shift codes "
                f"{', '.join(cfg['night_shift_codes'])}; blank for every other shift - never N.")
    return (f"NextDayLogout = {cfg['next_day_logout_value']} for shifts whose logout time is on the next day "
            "(crossing midnight, from the shift times); blank for every other shift - never N.")


@router.get("/employee-mappings")
def get_employee_mappings():
    return {"items": employee_mappings.list_mappings()}


@router.post("/employee-mappings")
def add_employee_mapping(req: EmployeeMappingRequest):
    return employee_mappings.remember(req.roster_name, req.employee_no, req.employee_name)


@router.put("/employee-mappings/{mapping_id}")
def edit_employee_mapping(mapping_id: str, req: EmployeeMappingUpdate):
    return employee_mappings.update(mapping_id, req.roster_name, req.employee_no, req.employee_name)


@router.delete("/employee-mappings/{mapping_id}")
def delete_employee_mapping(mapping_id: str):
    employee_mappings.delete(mapping_id)
    return {"deleted": True}


@router.put("/settings")
def put_settings(req: SettingsRequest):
    return {"editable": history.save_settings(req.model_dump(exclude_none=True))}


@router.post("/maintenance/cleanup")
def cleanup():
    return cleanup_stale()
