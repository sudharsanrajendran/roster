from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import FileResponse

from ..config import AppError, settings
from ..models.schemas import ProcessRequest
from ..services import history, processor
from ..utils.files import check_id

router = APIRouter(prefix="/api", tags=["processing"])

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.post("/process")
def process(req: ProcessRequest):
    """Generate the updated workbook after the administrator approved the previewed changes."""
    return processor.process(req)


@router.get("/download/{file_id}")
def download(file_id: str):
    """Only generated (validated) outputs can be downloaded - uploads are never exposed."""
    check_id(file_id)
    path = settings.output_dir / f"{file_id}.xlsx"
    if not path.exists():
        raise AppError("The generated file is no longer available.", 404, code="file_not_found")
    record = history.find_record(file_id)
    if record is None:
        raise AppError("Unknown generated file.", 404, code="file_not_found")
    name = record.get("output_filename") or "RosterData_Updated.xlsx"
    return FileResponse(path, media_type=XLSX, filename=name, headers={"Cache-Control": "no-store"})
