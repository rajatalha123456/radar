"""Split text into overlapping chunks for embedding (KB-07)."""

import re

# Roughly 4 characters per token. KB chunks are kept small (~500 tokens) so that the top-8
# retrieved chunks fit comfortably in a prompt (Section 7, rule 9).
DEFAULT_CHUNK_CHARS = 2000
DEFAULT_OVERLAP_CHARS = 200


def chunk_text(
    text: str, max_chars: int = DEFAULT_CHUNK_CHARS, overlap: int = DEFAULT_OVERLAP_CHARS
) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    pieces: list[str] = []
    for p in paragraphs:
        if len(p) <= max_chars:
            pieces.append(p)
        else:
            pieces.extend(_split_long(p, max_chars))

    chunks: list[str] = []
    current = ""
    for piece in pieces:
        candidate = f"{current}\n\n{piece}" if current else piece
        if len(candidate) <= max_chars:
            current = candidate
            continue
        chunks.append(current)
        tail = current[-overlap:] if overlap else ""
        current = (
            f"{tail}\n\n{piece}" if tail and len(tail) + len(piece) + 2 <= max_chars else piece
        )
    if current:
        chunks.append(current)
    return chunks


def _split_long(paragraph: str, max_chars: int) -> list[str]:
    sentences = re.split(r"(?<=[.!?۔])\s+", paragraph)
    out: list[str] = []
    current = ""
    for s in sentences:
        while len(s) > max_chars:  # one enormous "sentence": hard split
            if current:
                out.append(current)
                current = ""
            out.append(s[:max_chars])
            s = s[max_chars:]
        candidate = f"{current} {s}".strip()
        if len(candidate) <= max_chars:
            current = candidate
        else:
            out.append(current)
            current = s
    if current:
        out.append(current)
    return out
