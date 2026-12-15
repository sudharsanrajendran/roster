"""NOC Shift Roster Automation System - FastAPI application."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import auth
from .config import AppError, settings
from .routers import analysis, processing, system, upload
from .services import history, shift_mapping
from .utils.files import cleanup_stale

log = logging.getLogger("noc-roster")


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings.ensure_dirs()
    shift_mapping.load_codes()            # seeds the editable mapping on first start
    history.apply_runtime(history.load_settings())
    removed = cleanup_stale()
    log.info("Startup cleanup removed %s", removed)
    yield


auth_config = auth.AuthConfig()
_docs = not auth_config.enabled          # the interactive API docs are only offered without sign-in (local use)
app = FastAPI(title=settings.app_name, version=settings.version, lifespan=lifespan,
              docs_url="/docs" if _docs else None, redoc_url="/redoc" if _docs else None,
              openapi_url="/openapi.json" if _docs else None)

# Sign-in check (Microsoft Entra ID) - installed before CORS so that CORS wraps it and a
# "please sign in" response still reaches the browser with the right CORS headers.
auth.install(app, auth_config)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_origin_regex=settings.cors_origin_regex,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


@app.exception_handler(AppError)
async def app_error_handler(_: Request, exc: AppError):
    return JSONResponse(status_code=exc.status_code,
                        content={"error": exc.code, "message": exc.message, "details": exc.details})


@app.exception_handler(RequestValidationError)
async def validation_handler(_: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={
        "error": "invalid_request", "message": "The request is invalid.",
        "details": [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()]})


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception):
    log.exception("Unhandled error")
    return JSONResponse(status_code=500, content={
        "error": "internal_error", "message": "An unexpected error occurred while processing the workbook.",
        "details": [type(exc).__name__]})


for r in (system.router, upload.router, analysis.router, processing.router):
    app.include_router(r)

# Optional: serve the production build of the React app from the same origin.
_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _dist.exists():
    app.mount("/assets", StaticFiles(directory=_dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        if path.startswith("api/"):
            return JSONResponse(status_code=404, content={"error": "not_found", "message": "Unknown API route."})
        candidate = (_dist / path).resolve()
        if path and candidate.is_file() and _dist.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(_dist / "index.html")
