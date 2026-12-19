from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import FileResponse

from ..config import AppError, settings
from ..models.schemas import NextMonthRequest, ProcessRequest
from ..services import history, next_month, processor
from ..utils.files import check_id

router = APIRouter(prefix="/api", tags=["processing"])

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.post("/process")
def process(req: ProcessRequest):
    """Generate the updated workbook after the administrator approved the previewed changes."""
    return processor.process(req)


# "Create next month shift roster" is switched off for now (kept for later). To turn it back on, remove the
# comment marks below and set NEXT_MONTH_ENABLED = true in frontend/src/pages/AutomationPage.tsx.
# @router.post("/next-month-roster")
# def next_month_roster(req: NextMonthRequest):
#     """Create next month's shift roster from each uploaded roster - one workbook per team, never combined."""
#     for fid in req.roster_file_ids:
#         check_id(fid)
#     return next_month.generate(req.roster_file_ids)


@router.get("/download/{file_id}")
def download(file_id: str):
    """Only generated (validated) outputs can be downloaded - uploads are never exposed."""
    check_id(file_id)
    path = settings.output_dir / f"{file_id}.xlsx"
    if not path.exists():
        raise AppError("The generated file is no longer available.", 404, code="file_not_found")
    record = history.find_record(file_id)
    name = next_month.output_name(file_id) if record is None else record.get("output_filename")
    if record is None and name is None:
        raise AppError("Unknown generated file.", 404, code="file_not_found")
    name = name or "RosterData_Updated.xlsx"
    return FileResponse(path, media_type=XLSX, filename=name, headers={"Cache-Control": "no-store"})
