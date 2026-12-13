"""Placeholder redaction for internal data sent to free-tier AI (BRD Section 7, data privacy).

Person names, email addresses, phone numbers, CNIC numbers and money amounts are replaced
with stable placeholders such as `[PERSON_1]` before a call, and restored in the AI result
afterwards.
Names are found from a list of known names (users, contacts) plus honorific patterns.
"""

import re
from collections.abc import Iterable
from typing import Any

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE = re.compile(
    r"(?<![\w])(?:"
    r"(?:\+|00)\d{1,3}[\s.-]?\(?\d{2,4}\)?(?:[\s.-]?\d{2,4}){2,4}"  # international
    r"|03\d{2}[\s.-]?\d{7}"  # Pakistani mobile 03xx-xxxxxxx
    r"|\(?0\d{2,3}\)?[\s.-]?\d{6,8}"  # Pakistani landline (051) 1234567
    r"|(?:UAN|uan)[:\s]*\d{3}[\s.-]?\d{3}[\s.-]?\d{3}"  # UAN 111-222-333
    r")(?![\w])"
)
# Pakistani national identity card number: 12345-1234567-1 (or the same 13 digits unbroken).
_CNIC = re.compile(r"(?<![\w-])\d{5}-?\d{7}-?\d(?![\w-])")
_CURRENCY = r"(?:PKR|Rs\.?|USD|US\$|\$|EUR|€|GBP|£|AED)"
_MAGNITUDE = r"(?:\s?(?:million|billion|crore|lakh|lac|thousand|mn|bn|[kKmM])\b)?"
_NUMBER = r"\d[\d,]*(?:\.\d+)?"
_AMOUNT = re.compile(
    rf"(?<![A-Za-z]){_CURRENCY}\s?{_NUMBER}{_MAGNITUDE}"
    rf"|{_NUMBER}{_MAGNITUDE}\s?(?:PKR|USD|rupees|dollars|Rs\.?)(?![A-Za-z])",
    re.IGNORECASE,
)
_HONORIFIC_NAME = re.compile(
    r"\b(?:Mr|Mrs|Ms|Miss|Dr|Prof|Engr|Sir|Madam|Syed|Mian|Ch)\.?\s+"
    r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2}"
)
_PLACEHOLDER = re.compile(r"\[(PERSON|EMAIL|PHONE|CNIC|AMOUNT)_\d+\]")


class Redactor:
    def __init__(self, known_names: Iterable[str] = ()) -> None:
        names = {n.strip() for n in known_names if n and len(n.strip()) >= 3}
        # Longest first so "Ali Raza Khan" wins over "Ali Raza".
        self._name_patterns = [
            re.compile(rf"(?<!\w){re.escape(n)}(?!\w)", re.IGNORECASE)
            for n in sorted(names, key=len, reverse=True)
        ]
        self._forward: dict[tuple[str, str], str] = {}
        self._reverse: dict[str, str] = {}
        self._counters: dict[str, int] = {}

    @property
    def mapping(self) -> dict[str, str]:
        """Placeholder -> original value."""
        return dict(self._reverse)

    def _placeholder(self, kind: str, original: str) -> str:
        key = (kind, original.lower())
        if key not in self._forward:
            self._counters[kind] = self._counters.get(kind, 0) + 1
            ph = f"[{kind}_{self._counters[kind]}]"
            self._forward[key] = ph
            self._reverse[ph] = original
        return self._forward[key]

    def _sub(self, pattern: re.Pattern[str], kind: str, text: str) -> str:
        def repl(m: re.Match[str]) -> str:
            if _PLACEHOLDER.fullmatch(m.group(0)):
                return m.group(0)
            return self._placeholder(kind, m.group(0))

        return pattern.sub(repl, text)

    def redact(self, text: str) -> str:
        text = self._sub(_EMAIL, "EMAIL", text)
        text = self._sub(_CNIC, "CNIC", text)  # before phones: 13 digits look like a number too
        text = self._sub(_AMOUNT, "AMOUNT", text)
        text = self._sub(_PHONE, "PHONE", text)
        for pattern in self._name_patterns:
            text = self._sub(pattern, "PERSON", text)
        return self._sub(_HONORIFIC_NAME, "PERSON", text)

    def redact_obj(self, value: Any) -> Any:
        """Redact every string inside a JSON-like structure (keys are left alone)."""
        if isinstance(value, str):
            return self.redact(value)
        if isinstance(value, list):
            return [self.redact_obj(v) for v in value]
        if isinstance(value, dict):
            return {k: self.redact_obj(v) for k, v in value.items()}
        return value

    def restore(self, value: Any) -> Any:
        """Put the original values back into an AI result (recursively)."""
        if isinstance(value, str):
            return _PLACEHOLDER.sub(lambda m: self._reverse.get(m.group(0), m.group(0)), value)
        if isinstance(value, list):
            return [self.restore(v) for v in value]
        if isinstance(value, dict):
            return {k: self.restore(v) for k, v in value.items()}
        return value
