"""Page-exact PDF extraction, page-range parsing, URI collection, and control-character cleanup."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any


def clean_control_chars(text: str | None) -> str:
    """Strip non-printable binary control characters while preserving newlines and tabs."""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text or "")


def parse_page_range(spec: str | None, total_pages: int) -> tuple[int, int]:
    """Parse a 1-indexed page specification like '3' or '2-5' clamped to [1, total_pages]."""
    if total_pages <= 0:
        raise ValueError("total_pages must be positive")
    if not spec or not spec.strip():
        return 1, total_pages
    raw = spec.strip()
    if "-" in raw:
        left, _, right = raw.partition("-")
        start = max(1, int(left.strip()))
        end = min(total_pages, int(right.strip() or start))
    else:
        start = max(1, min(total_pages, int(raw)))
        end = start
    if start > end:
        raise ValueError(f"Invalid page range '{spec}' for document with {total_pages} pages")
    return start, end


def extract_pdf_pages(pdf_path: Path, *, page_range: str | None = None) -> dict[str, Any]:
    """Extract per-page text and embedded hyperlinks from a local PDF using optional `pypdf` or `pymupdf`."""
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")

    engine = ""
    raw_pages: list[str] = []
    links: dict[int, list[str]] = {}

    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(pdf_path))
        engine = "pypdf"
        raw_pages = [clean_control_chars(p.extract_text() or "") for p in reader.pages]
        start, end = parse_page_range(page_range, len(raw_pages))
        for pno in range(start, end + 1):
            page_links: list[str] = []
            for annot in reader.pages[pno - 1].get("/Annots") or []:
                obj = annot.get_object()
                uri = (obj.get("/A") or {}).get("/URI") if isinstance(obj, dict) else None
                if uri and str(uri).startswith(("http://", "https://")):
                    page_links.append(str(uri))
            if page_links:
                links[pno] = sorted(set(page_links))
    except ImportError:
        try:
            import pymupdf  # type: ignore

            engine = "pymupdf"
            with pymupdf.open(str(pdf_path)) as doc:
                raw_pages = [clean_control_chars(page.get_text("text") or "") for page in doc]
                start, end = parse_page_range(page_range, len(raw_pages))
                for pno in range(start, end + 1):
                    page_links = [
                        str(item["uri"])
                        for item in doc[pno - 1].get_links()
                        if item.get("uri") and str(item["uri"]).startswith(("http://", "https://"))
                    ]
                    if page_links:
                        links[pno] = sorted(set(page_links))
        except ImportError as exc:
            raise ImportError(
                "PDF extraction requires an optional PDF backend. Install with: pip install 'sci-lit-harvester[pdf]'"
            ) from exc

    selected = [{"page": pno, "text": raw_pages[pno - 1]} for pno in range(start, end + 1)]
    return {
        "file": str(pdf_path),
        "engine": engine,
        "total_pages": len(raw_pages),
        "start_page": start,
        "end_page": end,
        "pages": selected,
        "links": links,
    }


def format_pages_markdown(extracted: dict[str, Any]) -> str:
    """Format extracted pages with explicit HTML page markers for downstream quote-search."""
    blocks: list[str] = []
    for item in extracted.get("pages") or []:
        pno = item["page"]
        blocks.append(f"<!-- page: {pno} -->\n## Page {pno}\n\n{item['text']}".strip())
    return "\n\n---\n\n".join(blocks)
