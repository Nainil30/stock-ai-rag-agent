"""Filing parsing and section-aware chunking (SPEC §12).

HTML → text (tables kept as pipe rows), split by Item headings, ~800-token chunks with 100-token
overlap that never cross a section boundary. Token counts are approximated as words × 1.3.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any

WORDS_PER_TOKEN = 1 / 1.3
CHUNK_TOKENS = 800
OVERLAP_TOKENS = 100

ITEM_RE = re.compile(
    r"^\s*(?:part\s+i+\s*[,.\-–—]?\s*)?item\s+(\d{1,2}[a-c]?)\s*[.:\-–—]?", re.I | re.M
)
TARGET_SECTIONS = {
    "10-K": {"1": "Item 1 Business", "1A": "Item 1A Risk Factors", "7": "Item 7 MD&A"},
    "10-Q": {"2": "Part I Item 2 MD&A"},
}
BOILERPLATE = re.compile(
    r"(table of contents|forward-looking statements? (are|is) subject|^\s*\d+\s*$)", re.I
)


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    ticker: str
    cik: int
    form: str
    filed: date
    period_end: date | None
    section: str
    accn: str
    url: str
    text: str

    def to_row(self) -> dict[str, Any]:
        return asdict(self)


def html_to_text(html: str) -> str:
    from bs4 import BeautifulSoup  # noqa: PLC0415

    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()
    for ix in soup.find_all(re.compile(r"^ix:header$", re.I)):
        ix.decompose()
    for table in soup.find_all("table"):
        rows = []
        for tr in table.find_all("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            cells = [c for c in cells if c and c not in {"$", ")", "%"}]
            if cells:
                rows.append("| " + " | ".join(cells) + " |")
        table.replace_with("\n" + "\n".join(rows) + "\n")
    text = soup.get_text("\n")
    text = text.replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    out: list[str] = []
    for ln in lines:
        if not ln or BOILERPLATE.search(ln):
            if out and out[-1] != "":
                out.append("")
            continue
        out.append(ln)
    return "\n".join(out).strip()


def split_sections(text: str, form: str) -> dict[str, str]:
    """Return {section label: text} for the items we index; the longest span per item wins
    (so the table of contents loses to the real section)."""
    targets = TARGET_SECTIONS.get(form.upper().removesuffix("/A"))
    if targets is None:
        return {"Full text": text} if text.strip() else {}
    heads = [(m.start(), m.group(1).upper()) for m in ITEM_RE.finditer(text)]
    best: dict[str, str] = {}
    for i, (pos, item) in enumerate(heads):
        if item not in targets:
            continue
        end = heads[i + 1][0] if i + 1 < len(heads) else len(text)
        body = text[pos:end].strip()
        label = targets[item]
        if len(body) > len(best.get(label, "")):
            best[label] = body
    return {k: v for k, v in best.items() if len(v.split()) > 40}


def chunk_words(
    text: str, size_tokens: int = CHUNK_TOKENS, overlap_tokens: int = OVERLAP_TOKENS
) -> list[str]:
    words = text.split()
    size = max(1, int(size_tokens * WORDS_PER_TOKEN))
    step = max(1, size - int(overlap_tokens * WORDS_PER_TOKEN))
    out: list[str] = []
    for start in range(0, len(words), step):
        piece = words[start : start + size]
        if len(piece) < 20 and out:
            break
        out.append(" ".join(piece))
        if start + size >= len(words):
            break
    return out


def chunk_document(
    text: str,
    *,
    ticker: str,
    cik: int,
    form: str,
    filed: date,
    period_end: date | None,
    accn: str,
    url: str,
    section_override: str | None = None,
) -> list[Chunk]:
    sections = {section_override: text} if section_override else split_sections(text, form)
    chunks: list[Chunk] = []
    for label, body in sections.items():
        slug = re.sub(r"[^A-Za-z0-9]+", "", label)[:16]
        for i, piece in enumerate(chunk_words(body)):
            chunks.append(
                Chunk(
                    chunk_id=f"{ticker}:{accn}:{slug}:{i}",
                    ticker=ticker,
                    cik=cik,
                    form=form,
                    filed=filed,
                    period_end=period_end,
                    section=label,
                    accn=accn,
                    url=url,
                    text=piece,
                )
            )
    return chunks
