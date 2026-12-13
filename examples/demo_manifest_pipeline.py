"""Offline end-to-end demonstration of DOI verification, _manifest.json provenance, and quote search."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from sci_lit_harvester.acquisition import (  # noqa: E402
    fetch_fulltext,
    quote_search,
    verify_manifest,
)


def _mock_http_fetch(url: str, *, params=None, as_json: bool = True, **kwargs):
    del params, kwargs
    if "api.crossref.org/works/" in url:
        return {
            "message": {
                "DOI": "10.1093/nar/gku1061",
                "title": ["Europe PMC: a full-text literature database for the life sciences"],
                "author": [{"name": "The Europe PMC Consortium"}],
                "published-print": {"date-parts": [[2015, 1]]},
                "container-title": ["Nucleic Acids Research"],
                "update-to": [],
            }
        }
    if "api.openalex.org/works/" in url:
        return {
            "id": "https://openalex.org/W2163002530",
            "publication_year": 2015,
            "cited_by_count": 412,
            "is_retracted": False,
            "open_access": {"is_oa": True, "oa_url": "https://europepmc.org/articles/PMC4383902"},
            "abstract_inverted_index": {"Europe": [0], "PMC": [1], "provides": [2], "full": [3], "text.": [4]},
        }
    if "europepmc/webservices/rest/search" in url:
        return {"resultList": {"result": [{"pmcid": "PMC4383902"}]}}
    if url.endswith("/fullTextXML") and not as_json:
        return (
            "<article><body>"
            "<p><!-- page: 2 --> Europe PMC indexes more than 3.3 million full-text articles for programmatic text mining and reproducible citation audits.</p>"
            "<p>All open-access XML records preserve section structure and persistent identifiers for downstream verification.</p>"
            "</body></article>"
        )
    raise AssertionError(f"Unexpected mocked URL: {url}")


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        src_dir = Path(tmp) / "sources"
        with patch("sci_lit_harvester.acquisition.http_fetch", side_effect=_mock_http_fetch):
            acquired = fetch_fulltext("10.1093/nar/gku1061", src_dir)
        manifest_audit = verify_manifest(src_dir)
        hits = quote_search(src_dir, "3.3 million full-text articles")

        print(json.dumps({"acquired": acquired, "manifest_audit": manifest_audit, "quote_hits": hits}, indent=2))
        assert acquired["ok"] and manifest_audit["ok"] and len(hits) == 1


if __name__ == "__main__":
    main()
