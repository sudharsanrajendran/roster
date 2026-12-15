from __future__ import annotations

from fastapi import APIRouter

from ..models.schemas import AnalyzeRequest, AutoRunRequest, MatchRequest, PreviewRequest
from ..services import employee_mappings, processor
from ..services.analysis import analysis_to_api
from ..services.matcher import match_employees

router = APIRouter(prefix="/api", tags=["analysis"])


@router.post("/analyze")
def analyze_files(req: AnalyzeRequest):
    """Inspect both workbooks dynamically and extract every employee's shift date ranges."""
    ctx = processor.context_for(req)
    return analysis_to_api(ctx)


@router.post("/match-employees")
def match(req: MatchRequest):
    ctx = processor.context_for(req)
    result = match_employees(ctx.employees, ctx.rd.employees, req.manual_matches,
                             employee_mappings.by_roster_name())
    return {"ready": ctx.ready, "blockers": ctx.blockers, **result}


@router.post("/preview")
def preview(req: PreviewRequest):
    """Everything that would change - computed without writing the final workbook."""
    return processor.preview(req)


@router.post("/auto-run")
def auto_run(req: AutoRunRequest):
    """One click: detect, match (re-using saved matches), build date ranges, dry-run and validate.
    Returns the preview; /api/process writes the final workbook after approval."""
    return processor.auto_run(req)
