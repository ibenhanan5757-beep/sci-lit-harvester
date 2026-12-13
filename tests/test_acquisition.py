"""Offline mocked unit tests for DOI verification, retraction checks, _manifest.json, and quote search."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sci_lit_harvester.acquisition import (
    MANIFEST_FILENAME,
    MANIFEST_SCHEMA,
    fetch_fulltext,
    format_citation,
    quote_search,
    record_download,
    verify_doi,
    verify_manifest,
)
from sci_lit_harvester.connectors import PaperRecord, reset_rate_limit_state


class TestAcquisition(unittest.TestCase):
    def setUp(self) -> None:
        reset_rate_limit_state()

    def test_verify_doi_detects_retraction_and_formats_citations(self) -> None:
        def _fake_fetch(url: str, *, params=None, as_json: bool = True, **kwargs):
            del params, as_json, kwargs
            if "api.crossref.org/works/" in url:
                return {
                    "message": {
                        "DOI": "10.1000/ret.1",
                        "title": ["Retracted Empirical Claim"],
                        "author": [{"given": "Ada", "family": "Lovelace"}],
                        "published-print": {"date-parts": [[2024, 5]]},
                        "container-title": ["Journal of Verification"],
                        "update-to": [{"type": "retraction"}],
                    }
                }
            if "api.openalex.org/works/" in url:
                return {"id": "https://openalex.org/W55", "is_retracted": True, "cited_by_count": 3, "open_access": {}}
            raise AssertionError(url)

        with patch("sci_lit_harvester.acquisition.http_fetch", side_effect=_fake_fetch):
            res = verify_doi("https://doi.org/10.1000/ret.1")
            self.assertTrue(res["found"])
            self.assertTrue(res["retracted"])
            self.assertIn("Lovelace", res["apa7"])
            self.assertIn("@article{", res["bibtex"])

        ieee = format_citation(
            PaperRecord(title="Sample Title", authors=["Alice Smith", "Bob Jones"], year=2025, venue="ACL", doi="10.1000/x"),
            style="ieee",
        )
        self.assertIn("Alice Smith, Bob Jones", ieee)

    def test_fetch_fulltext_writes_manifest_and_integrates_with_sci_agent_guard(self) -> None:
        def _fake_fetch(url: str, *, params=None, as_json: bool = True, **kwargs):
            del params, kwargs
            if "api.crossref.org/works/" in url:
                return {
                    "message": {
                        "DOI": "10.1093/nar/gku1061",
                        "title": ["Europe PMC Infrastructure"],
                        "author": [{"name": "Europe PMC Consortium"}],
                        "published-print": {"date-parts": [[2015, 1]]},
                        "container-title": ["Nucleic Acids Research"],
                        "update-to": [],
                    }
                }
            if "api.openalex.org/works/" in url:
                return {"id": "https://openalex.org/W1", "is_retracted": False, "cited_by_count": 100, "open_access": {"is_oa": True}}
            if "europepmc/webservices/rest/search" in url:
                return {"resultList": {"result": [{"pmcid": "PMC4383902"}]}}
            if url.endswith("/fullTextXML") and not as_json:
                return (
                    "<article><body>"
                    "<p><!-- page: 4 --> The repository preserves 98.5% full-text coverage across peer-reviewed life science journals.</p>"
                    "<p>Second paragraph ensures sufficient character count for XML verification.</p>"
                    "</body></article>"
                )
            raise AssertionError(url)

        with tempfile.TemporaryDirectory() as tmp:
            src_dir = Path(tmp) / "sources"
            with patch("sci_lit_harvester.acquisition.http_fetch", side_effect=_fake_fetch):
                fetched = fetch_fulltext("10.1093/nar/gku1061", src_dir)
            self.assertTrue(fetched["ok"])
            manifest = json.loads((src_dir / MANIFEST_FILENAME).read_text(encoding="utf-8"))
            self.assertEqual(manifest["schema"], MANIFEST_SCHEMA)
            self.assertTrue(verify_manifest(src_dir)["ok"])

            hits = quote_search(src_dir, "98.5% full-text coverage")
            self.assertEqual(len(hits), 1)

            paged = src_dir / "paged_extract.md"
            paged.write_text(
                "<!-- page: 4 -->\nThe verified empirical observation records 98.5% coverage across 120 samples.",
                encoding="utf-8",
            )
            record_download(src_dir, paged, source_url="https://example.org/paged.pdf", doi="10.1000/paged")
            paged_hits = quote_search(src_dir, "98.5% coverage across 120 samples")
            self.assertEqual(len(paged_hits), 1)
            self.assertEqual(paged_hits[0]["page"], 4)

            # Tamper source file to confirm hash verification catches corruption
            target = Path(fetched["file"])
            target.write_text("tampered contents" * 10, encoding="utf-8")
            bad = verify_manifest(src_dir)
            self.assertFalse(bad["ok"])
            self.assertEqual(bad["corrupted"][0]["filename"], target.name)

            # Verify cross-package schema compatibility if sci_agent_guard is importable locally
            guard_src = Path(__file__).resolve().parents[2] / "sci-agent-guard" / "src"
            if guard_src.is_dir():
                sys.path.insert(0, str(guard_src))
                from sci_agent_guard.provenance import verify_manifest as guard_verify_manifest

                # Restore valid hash first
                target.write_text("Restored clean content for cross-package test " * 5, encoding="utf-8")
                record_download(src_dir, target, source_url="https://europepmc.org", doi="10.1093/nar/gku1061")
                self.assertTrue(guard_verify_manifest(src_dir)["ok"])

    def test_fetch_blocks_retracted_paper(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch(
                "sci_lit_harvester.acquisition.verify_doi",
                return_value={"found": True, "doi": "10.1000/bad", "retracted": True, "record": {}},
            ):
                res = fetch_fulltext("10.1000/bad", Path(tmp))
                self.assertFalse(res["ok"])
                self.assertTrue(res["retracted"])


if __name__ == "__main__":
    unittest.main()
