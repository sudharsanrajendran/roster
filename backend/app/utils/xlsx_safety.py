"""Package-level safety checks for uploaded workbooks.

* ``validate_package`` - rejects non-OOXML files, zip bombs and path-traversal entries.
* ``scan_features``    - lists workbook features that OpenPyXL cannot round-trip. A workbook that
  contains any of the *blocking* features cannot be updated without visual changes, so the
  application refuses to modify it (specification section 19).

Nothing in an uploaded workbook is ever executed: macros are never run and are never kept.
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

from ..config import AppError, settings

_BLOCKING_PART_PREFIXES: list[tuple[str, str]] = [
    ("xl/charts/", "embedded charts"),
    ("xl/chartsheets/", "chart sheets"),
    ("xl/media/", "embedded pictures"),
    ("xl/pivotTables/", "pivot tables"),
    ("xl/pivotCache/", "pivot caches"),
    ("xl/slicers/", "slicers"),
    ("xl/timelines/", "timelines"),
    ("xl/externalLinks/", "external workbook links"),
    ("xl/activeX/", "ActiveX controls"),
    ("xl/ctrlProps/", "form controls"),
    ("xl/embeddings/", "embedded objects"),
    ("xl/richData/", "rich data types"),
    ("xl/threadedComments/", "threaded comments"),
    ("xl/queryTables/", "query tables"),
    ("xl/model/", "data model"),
]
_BLOCKING_PARTS = {"xl/vbaProject.bin": "VBA macros"}
_BLOCKING_SHEET_MARKERS = [
    ("x14:conditionalFormatting", "extended conditional formatting (x14)"),
    ("x14:dataValidation", "extended data validation (x14)"),
    ("x14:sparklineGroup", "sparklines"),
    ("x14:slicer", "slicers"),
    ("<tableParts", "Excel tables"),
    ("<controls", "form controls"),
    ("<legacyDrawingHF", "picture in header/footer"),
]
_DRAWING_CONTENT = re.compile(r"<(?:xdr:)?(?:sp|pic|graphicFrame|cxnSp|grpSp|contentPart)[\s>]")
_BENIGN_DROPPED = {
    "docProps/": "document properties are regenerated",
    "xl/calcChain.xml": "calculation chain is rebuilt by Excel",
    "customXml/": "SharePoint / metadata parts (not visible in the sheet)",
    "xl/printerSettings/": "printer driver settings",
}


def validate_package(path: Path) -> None:
    """Raise AppError unless ``path`` is a sane OOXML zip container."""
    if not zipfile.is_zipfile(path):
        raise AppError("The file is not a valid Excel (.xlsx) package.", 422, code="invalid_workbook")
    with zipfile.ZipFile(path) as zf:
        infos = zf.infolist()
        if len(infos) > settings.max_zip_entries:
            raise AppError("The workbook contains too many internal parts.", 422, code="invalid_workbook")
        total = 0
        for info in infos:
            name = info.filename
            if name.startswith(("/", "\\")) or ".." in Path(name).parts or ":" in name.split("/")[0]:
                raise AppError("The workbook contains unsafe internal paths.", 422, code="unsafe_workbook")
            total += info.file_size
        if total > settings.max_uncompressed_bytes:
            raise AppError("The workbook expands to an unreasonable size.", 422, code="unsafe_workbook")
        names = set(zf.namelist())
        if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
            raise AppError("The file is not an Excel workbook (xl/workbook.xml is missing).", 422,
                           code="invalid_workbook")


def scan_features(path: Path) -> dict[str, list[str]]:
    """Return ``{"blocking": [...], "warnings": [...]}`` for features OpenPyXL cannot preserve."""
    blocking: list[str] = []
    warnings: list[str] = []
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        for prefix, label in _BLOCKING_PART_PREFIXES:
            if any(n.startswith(prefix) for n in names):
                blocking.append(label)
        for part, label in _BLOCKING_PARTS.items():
            if part in names:
                blocking.append(label)
        for n in names:
            if n.startswith("xl/drawings/") and n.endswith(".xml") and "/_rels/" not in n:
                xml = zf.read(n).decode("utf-8", "ignore")
                if _DRAWING_CONTENT.search(xml):
                    blocking.append("shapes / drawings on a worksheet")
                    break
        for n in names:
            if re.match(r"xl/worksheets/sheet\d+\.xml$", n):
                xml = zf.read(n).decode("utf-8", "ignore")
                for marker, label in _BLOCKING_SHEET_MARKERS:
                    if marker in xml:
                        blocking.append(label)
                if "<extLst" in xml and not any(m in xml for m, _ in _BLOCKING_SHEET_MARKERS[:4]):
                    warnings.append("worksheet extension list (extLst) will not be carried over")
        for prefix, why in _BENIGN_DROPPED.items():
            if any(n == prefix or n.startswith(prefix) for n in names):
                warnings.append(f"{prefix.rstrip('/')}: {why}")
        if any(n.startswith("xl/drawings/vmlDrawing") for n in names) or any(
                n.startswith("xl/comments") for n in names):
            warnings.append("cell comment boxes are re-generated by OpenPyXL (comment text is preserved)")
    # de-duplicate, keep order
    seen: set[str] = set()
    return {
        "blocking": [x for x in blocking if not (x in seen or seen.add(x))],
        "warnings": list(dict.fromkeys(warnings)),
    }


def part_names(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as zf:
        return zf.namelist()
