"""Detect common contact details and identifiers before ingesting text."""

import re
import unicodedata

_MASK = "[redacted]"
_PATTERNS = (
    re.compile(r"(?i)\b[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}\b"),
    re.compile(r"(?i)\b[A-Z]{5}\d{4}[A-Z]\b"),
    re.compile(r"(?<!\d)[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?!\d)"),
    re.compile(r"(?<!\w)(?:\+?1[ .-]?)?\(?[2-9]\d{2}\)?[ .-][2-9]\d{2}[ .-]\d{4}(?!\d)"),
    re.compile(r"(?<!\d)(?:\+91[ .-]?)?[6-9]\d{4}[ .-]?\d{5}(?!\d)"),
    re.compile(r"(?i)\b(?:sk[-_]|bearer\s+)[A-Za-z0-9_\-]{16,}\b"),
)


def mask_text(value: str) -> str:
    """Normalize text and replace patterns that could carry personal or secret data."""
    normalized = unicodedata.normalize("NFKC", value)
    masked = "".join(
        char for char in normalized if char in "\n\t" or unicodedata.category(char) not in {"Cc", "Cf"}
    )
    for pattern in _PATTERNS:
        masked = pattern.sub(_MASK, masked)
    return masked.strip()
