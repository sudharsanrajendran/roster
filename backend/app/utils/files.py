"""Secure temporary storage for uploaded workbooks.

* Files are stored under random 128-bit ids, never under the client-supplied name.
* Only ids that match ``^[a-f0-9]{32}$`` are ever turned into a path (prevents path traversal).
* Uploads are size-limited, magic-byte checked, zip-validated and opened once to prove they parse.
* Uploads are never served publicly; only generated outputs can be downloaded through the API.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import UploadFile
from openpyxl import load_workbook

from ..config import AppError, settings
from .xlsx_safety import scan_features, validate_package

ID_RE = re.compile(r"^[a-f0-9]{32}$")
_XLSX_MAGIC = b"PK\x03\x04"
_XLS_MAGIC = b"\xd0\xcf\x11\xe0"
KINDS = ("shift_roster", "roster_data")


def new_id() -> str:
    return uuid.uuid4().hex


def check_id(file_id: str) -> str:
    if not isinstance(file_id, str) or not ID_RE.match(file_id):
        raise AppError("Invalid file identifier.", 400, code="invalid_id")
    return file_id


def safe_display_name(name: str | None) -> str:
    base = os.path.basename((name or "file").replace("\\", "/"))
    base = re.sub(r"[^\w.\- ()]", "_", base, flags=re.UNICODE).strip() or "file"
    return base[:150]


def _meta_path(file_id: str) -> Path:
    return settings.upload_dir / f"{check_id(file_id)}.json"


def _data_path(file_id: str) -> Path:
    return settings.upload_dir / f"{check_id(file_id)}.xlsx"


def _convert_xls(src: Path, dest: Path) -> None:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        raise AppError(
            "Legacy .xls files need LibreOffice for conversion, which is not installed on the server. "
            "Please open the file in Excel and save it as .xlsx.", 415, code="xls_unsupported")
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        profile = tmp_dir / "profile"
        work_in = tmp_dir / "in.xls"
        shutil.copyfile(src, work_in)
        out_dir = tmp_dir / "out"
        out_dir.mkdir()
        try:
            subprocess.run(
                [soffice, f"-env:UserInstallation=file://{profile}", "--headless", "--convert-to", "xlsx",
                 "--outdir", str(out_dir), str(work_in)],
                check=True, capture_output=True, timeout=120)
        except (subprocess.SubprocessError, OSError) as exc:  # pragma: no cover - environment specific
            raise AppError("The .xls file could not be converted. Please save it as .xlsx and retry.", 422,
                           code="xls_conversion_failed") from exc
        produced = out_dir / "in.xlsx"
        if not produced.exists():  # pragma: no cover
            raise AppError("The .xls file could not be converted. Please save it as .xlsx and retry.", 422,
                           code="xls_conversion_failed")
        shutil.copyfile(produced, dest)


async def save_upload(upload: UploadFile, kind: str) -> dict[str, Any]:
    if kind not in KINDS:
        raise AppError("Unknown upload kind.", 400)
    settings.ensure_dirs()
    original = safe_display_name(upload.filename)
    ext = Path(original).suffix.lower()
    allowed = settings.roster_extensions if kind == "shift_roster" else settings.rosterdata_extensions
    if ext not in allowed:
        if kind == "roster_data" and ext in (".xls", ".xlsm"):
            why = ("RosterData must be .xlsx: converting .xls or dropping macros from .xlsm would change the "
                   "original template, which is not permitted.")
        else:
            why = ""
        raise AppError(f"Unsupported file type '{ext or 'none'}'. Allowed: {', '.join(allowed)}. {why}".strip(),
                       415, code="unsupported_extension")

    file_id = new_id()
    part = settings.upload_dir / f"{file_id}.part"
    size = 0
    try:
        with open(part, "wb") as fh:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                if size > settings.max_upload_bytes:
                    raise AppError(
                        f"File is larger than the {settings.max_upload_bytes // (1024 * 1024)} MB limit.", 413,
                        code="file_too_large")
                fh.write(chunk)
        if size == 0:
            raise AppError("The uploaded file is empty.", 422, code="empty_file")
        with open(part, "rb") as fh:
            head = fh.read(4)
        if ext == ".xls":
            if head != _XLS_MAGIC:
                raise AppError("The file content is not a genuine .xls workbook.", 422, code="invalid_workbook")
            _convert_xls(part, _data_path(file_id))
            part.unlink(missing_ok=True)
        else:
            if head != _XLSX_MAGIC:
                raise AppError("The file content is not a genuine Excel workbook.", 422, code="invalid_workbook")
            part.replace(_data_path(file_id))
        path = _data_path(file_id)
        validate_package(path)
        features = scan_features(path)
        try:
            wb = load_workbook(path, read_only=True, data_only=True, keep_vba=False)
            sheets = list(wb.sheetnames)
            wb.close()
        except Exception as exc:
            raise AppError("The workbook could not be opened. It may be corrupted or password protected.", 422,
                           code="invalid_workbook") from exc
        warnings = list(features["warnings"])
        if ext == ".xls":
            warnings.append("Converted from legacy .xls for reading")
        if ext == ".xlsm":
            warnings.append("Macros are ignored and never executed")
        if kind == "roster_data" and features["blocking"]:
            path.unlink(missing_ok=True)
            raise AppError(
                "This RosterData workbook contains features that cannot be preserved exactly "
                f"({', '.join(features['blocking'])}). To protect the original formatting the file was not "
                "accepted.", 422, details=features["blocking"], code="formatting_not_guaranteed")
        meta = {
            "file_id": file_id,
            "kind": kind,
            "filename": original,
            "size": size,
            "extension": ext,
            "sheets": sheets,
            "warnings": warnings,
            "uploaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        _meta_path(file_id).write_text(json.dumps(meta), encoding="utf-8")
        return meta
    except Exception:
        part.unlink(missing_ok=True)
        if not _meta_path(file_id).exists():
            _data_path(file_id).unlink(missing_ok=True)
        raise


def get_upload(file_id: str, kind: str | None = None) -> tuple[Path, dict[str, Any]]:
    mp = _meta_path(file_id)
    dp = _data_path(file_id)
    if not mp.exists() or not dp.exists():
        raise AppError("Uploaded file not found or expired. Please upload it again.", 404, code="file_not_found")
    meta = json.loads(mp.read_text(encoding="utf-8"))
    if kind and meta.get("kind") != kind:
        raise AppError(f"File {meta.get('filename')} is not a {kind.replace('_', ' ')} upload.", 400,
                       code="wrong_kind")
    return dp, meta


def delete_upload(file_id: str) -> None:
    for p in (_meta_path(file_id), _data_path(file_id)):
        p.unlink(missing_ok=True)


def cleanup_stale(now: float | None = None) -> dict[str, int]:
    """Remove expired uploads and expired generated outputs / backups."""
    now = now or time.time()
    removed = {"uploads": 0, "outputs": 0}
    upload_cutoff = now - settings.upload_ttl_hours * 3600
    if settings.upload_dir.exists():
        for p in settings.upload_dir.iterdir():
            if p.is_file() and p.stat().st_mtime < upload_cutoff:
                p.unlink(missing_ok=True)
                removed["uploads"] += 1
    out_cutoff = now - settings.output_retention_days * 86400
    for d in (settings.output_dir, settings.backup_dir):
        if d.exists():
            for p in d.iterdir():
                if p.is_file() and p.stat().st_mtime < out_cutoff:
                    p.unlink(missing_ok=True)
                    removed["outputs"] += 1
    return removed
