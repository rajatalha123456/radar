"""Free keyword matching shared by the IT pre-filter (D-51) and the sector tagger (SEC-01)."""

import re


def keyword_regex(keywords: list[str]) -> re.Pattern[str] | None:
    """Whole-word match; keywords with a capital letter (IT, ERP) are case-sensitive."""
    sensitive = [re.escape(k) for k in keywords if k and k != k.lower()]
    insensitive = [re.escape(k) for k in keywords if k and k == k.lower()]
    parts = []
    if insensitive:
        parts.append(rf"(?i:\b(?:{'|'.join(insensitive)})\b)")
    if sensitive:
        parts.append(rf"\b(?:{'|'.join(sensitive)})\b")
    return re.compile("|".join(parts)) if parts else None
