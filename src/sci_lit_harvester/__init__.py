"""sci-lit-harvester: Multi-database scholarly acquisition, SHA-256 provenance, PDF extraction, and exact verification."""
from __future__ import annotations

from sci_lit_harvester.acquisition import (
    MANIFEST_FILENAME,
    MANIFEST_SCHEMA,
    check_retraction_status,
    fetch_fulltext,
    format_citation,
    quote_search,
    record_download,
    verify_doi,
    verify_manifest,
)
from sci_lit_harvester.bibliometrics import citation_snowball, gap_radar
from sci_lit_harvester.connectors import (
    DATABASE_ADAPTERS,
    PaperRecord,
    search_literature,
)
from sci_lit_harvester.exact_verify import (
    compute_ph,
    compute_quadratic,
    compute_stoichiometry,
    safe_eval_math,
)
from sci_lit_harvester.pdf_extract import clean_control_chars, extract_pdf_pages, parse_page_range

__all__ = [
    "__version__",
    "DATABASE_ADAPTERS",
    "MANIFEST_FILENAME",
    "MANIFEST_SCHEMA",
    "PaperRecord",
    "check_retraction_status",
    "citation_snowball",
    "clean_control_chars",
    "compute_ph",
    "compute_quadratic",
    "compute_stoichiometry",
    "extract_pdf_pages",
    "fetch_fulltext",
    "format_citation",
    "gap_radar",
    "parse_page_range",
    "quote_search",
    "record_download",
    "safe_eval_math",
    "search_literature",
    "verify_doi",
    "verify_manifest",
]
__version__ = "1.0.0"
