from __future__ import annotations

from fastapi import APIRouter, File, UploadFile

from ..utils.files import delete_upload, save_upload

router = APIRouter(prefix="/api/upload", tags=["upload"])


@router.post("/shift-roster")
async def upload_shift_roster(file: UploadFile = File(...)):
    """Upload the NOC Shift Roster workbook (.xlsx / .xlsm / .xls). Read-only: never modified."""
    return await save_upload(file, "shift_roster")


@router.post("/roster-data")
async def upload_roster_data(file: UploadFile = File(...)):
    """Upload the RosterData template (.xlsx). The original is kept intact; output is a new file."""
    return await save_upload(file, "roster_data")


@router.delete("/{file_id}")
async def remove_upload(file_id: str):
    delete_upload(file_id)
    return {"deleted": True}
