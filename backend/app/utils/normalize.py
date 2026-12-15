"""Text normalisation helpers used by the analysis and matching engines."""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher


def norm_name(value: object) -> str:
    """Trim, ignore casing / accents / punctuation, collapse whitespace."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKD", str(value))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^0-9A-Za-z]+", " ", text.casefold())
    return re.sub(r"\s+", " ", text).strip()


def name_tokens(value: object) -> list[str]:
    n = norm_name(value)
    return n.split(" ") if n else []


def norm_header(value: object) -> str:
    """'Employee No *' -> 'employeeno'; 'LoginNoShow(Y/N)' -> 'loginnoshowyn'."""
    if value is None:
        return ""
    return re.sub(r"[^0-9a-z]+", "", str(value).casefold())


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def clean_text(value: object) -> str:
    """Display text: stripped, internal whitespace collapsed."""
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()
