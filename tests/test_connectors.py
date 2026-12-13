"""Offline mocked unit tests for sci_lit_harvester.connectors and bibliometrics."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sci_lit_harvester.bibliometrics import citation_snowball, gap_radar
from sci_lit_harvester.connectors import (
    clean_doi,
    http_fetch,
    reconstruct_openalex_abstract,
    reset_rate_limit_state,
    search_clinical_trials,
    search_literature,
    search_openfda_recalls,
)


class _DummyHTTPResponse:
    def __init__(self, body: str | dict, headers: dict[str, str] | None = None) -> None:
        self._bytes = (body if isinstance(body, str) else json.dumps(body)).encode("utf-8")
        self.headers = headers or {}

    def read(self) -> bytes:
        return self._bytes

    def __enter__(self):
        return self

    def __exit__(self, *args) -> None:
        return None


class TestConnectorsAndBibliometrics(unittest.TestCase):
    def setUp(self) -> None:
        reset_rate_limit_state()

    def test_clean_doi_and_abstract_reconstruction(self) -> None:
        self.assertEqual(clean_doi("https://dx.doi.org/10.1162/QSS_A_00022."), "10.1162/qss_a_00022")
        self.assertEqual(clean_doi("DOI: 10.1093/nar/gku1061"), "10.1093/nar/gku1061")
        idx = {"Hello": [0], "world": [1, 3], "scientometric": [2]}
        self.assertEqual(reconstruct_openalex_abstract(idx), "Hello world scientometric world")

    def test_http_fetch_quota_guard_and_disk_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / "cache"
            with patch("urllib.request.urlopen") as mock_open:
                mock_open.return_value = _DummyHTTPResponse({"ok": 1}, headers={"x-ratelimit-remaining": "5"})
                first = http_fetch("https://example.org/item", params={"q": "a"}, cache_dir=cache_dir, cache_ttl=3600)
                second = http_fetch("https://example.org/item", params={"q": "a"}, cache_dir=cache_dir, cache_ttl=3600)
                self.assertEqual(first, {"ok": 1})
                self.assertEqual(second, {"ok": 1})
                self.assertEqual(mock_open.call_count, 1)

        with patch("urllib.request.urlopen") as mock_open:
            mock_open.return_value = _DummyHTTPResponse(
                {"results": []},
                headers={"x-ratelimit-remaining": "0", "x-ratelimit-onetime-remaining": "0"},
            )
            http_fetch("https://api.openalex.org/works", params={"search": "test"})
            with self.assertRaises(RuntimeError):
                http_fetch("https://api.openalex.org/works", params={"search": "test2"})

    def test_search_literature_multi_db_dedup(self) -> None:
        arxiv_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <id>http://arxiv.org/abs/2605.02964v1</id>
            <published>2026-05-01T00:00:00Z</published>
            <title>Reward Hacking Benchmark</title>
            <summary>Evaluates reward hacking in tool-use agents.</summary>
            <author><name>Kunvar Thaman</name></author>
          </entry>
        </feed>"""

        def _dispatch(req, timeout=20.0):
            del timeout
            url = req.full_url
            if "api.openalex.org/works" in url:
                return _DummyHTTPResponse(
                    {
                        "results": [
                            {
                                "id": "https://openalex.org/W1",
                                "display_name": "Reward Hacking Benchmark",
                                "doi": "https://doi.org/10.48550/arxiv.2605.02964",
                                "publication_year": 2026,
                                "cited_by_count": 4,
                                "is_retracted": False,
                                "authorships": [{"author": {"display_name": "Kunvar Thaman"}}],
                                "open_access": {"is_oa": True, "oa_url": "https://arxiv.org/pdf/2605.02964"},
                            }
                        ]
                    }
                )
            if "export.arxiv.org/api/query" in url:
                return _DummyHTTPResponse(arxiv_xml)
            if "europepmc/webservices/rest/search" in url:
                return _DummyHTTPResponse(
                    {
                        "resultList": {
                            "result": [
                                {
                                    "pmcid": "PMC123456",
                                    "doi": "10.1093/nar/gku1061",
                                    "title": "Europe PMC Core",
                                    "authorString": "Author One, Author Two",
                                    "pubYear": "2024",
                                    "journalTitle": "NAR",
                                    "citedByCount": 12,
                                }
                            ]
                        }
                    }
                )
            raise AssertionError(f"Unexpected URL: {url}")

        with patch("urllib.request.urlopen", side_effect=_dispatch):
            res = search_literature("reward hacking", databases=["openalex", "arxiv", "europepmc"], limit=3)
            self.assertEqual(len(res), 2)
            self.assertEqual(res[0].doi, "10.48550/arxiv.2605.02964")
            self.assertEqual(res[1].database, "europepmc")

    def test_pubmed_crossref_semantic_doaj_fda_trials(self) -> None:
        def _dispatch(req, timeout=20.0):
            del timeout
            url = req.full_url
            if "esearch.fcgi" in url:
                return _DummyHTTPResponse({"esearchresult": {"idlist": ["12345"]}})
            if "esummary.fcgi" in url:
                return _DummyHTTPResponse(
                    {
                        "result": {
                            "12345": {
                                "title": "Biomedical Study",
                                "pubdate": "2025 Mar",
                                "fulljournalname": "BMJ",
                                "authors": [{"name": "Jane Doe"}],
                                "articleids": [{"idtype": "doi", "value": "10.1000/bmj.1"}],
                            }
                        }
                    }
                )
            if "api.crossref.org/works" in url:
                return _DummyHTTPResponse(
                    {
                        "message": {
                            "items": [
                                {
                                    "DOI": "10.1000/cr.1",
                                    "title": ["Crossref Record"],
                                    "author": [{"given": "Ada", "family": "Lovelace"}],
                                    "published-print": {"date-parts": [[2024, 1]]},
                                    "container-title": ["JSS"],
                                }
                            ]
                        }
                    }
                )
            if "semanticscholar.org" in url:
                return _DummyHTTPResponse(
                    {
                        "data": [
                            {
                                "title": "S2 Record",
                                "authors": [{"name": "Grace Hopper"}],
                                "year": 2025,
                                "venue": "ICML",
                                "externalIds": {"DOI": "10.1000/s2.1"},
                                "openAccessPdf": {"url": "https://example.org/s2.pdf"},
                                "citationCount": 9,
                            }
                        ]
                    }
                )
            if "doaj.org/api" in url:
                return _DummyHTTPResponse(
                    {
                        "results": [
                            {
                                "bibjson": {
                                    "title": "DOAJ Open Paper",
                                    "year": "2025",
                                    "author": [{"name": "Aliya Putri"}],
                                    "journal": {"title": "Jurnal Terbuka"},
                                    "identifier": [{"type": "doi", "id": "10.1000/doaj.1"}],
                                    "link": [{"url": "https://example.org/doaj"}],
                                }
                            }
                        ]
                    }
                )
            if "api.fda.gov" in url:
                return _DummyHTTPResponse(
                    {"results": [{"report_date": "20250102", "classification": "Class II", "status": "Ongoing", "reason_for_recall": "Labeling", "recalling_firm": "Lab Co"}]}
                )
            if "clinicaltrials.gov" in url:
                return _DummyHTTPResponse(
                    {
                        "studies": [
                            {
                                "protocolSection": {
                                    "identificationModule": {"nctId": "NCT0001", "briefTitle": "Trial Alpha"},
                                    "statusModule": {"overallStatus": "COMPLETED", "startDateStruct": {"date": "2024-01"}},
                                }
                            }
                        ]
                    }
                )
            raise AssertionError(f"Unexpected URL: {url}")

        with patch("urllib.request.urlopen", side_effect=_dispatch):
            res = search_literature("test", databases=["pubmed", "crossref", "semantic", "doaj"], limit=2)
            self.assertEqual(len(res), 4)
            fda_rows = search_openfda_recalls("aspirin")
            self.assertEqual(fda_rows[0]["classification"], "Class II")
            ct_rows = search_clinical_trials("asthma")
            self.assertEqual(ct_rows[0]["nct_id"], "NCT0001")

    def test_gap_radar_and_snowball(self) -> None:
        def _dispatch(req, timeout=20.0):
            del timeout
            url = req.full_url
            if "authorships.countries%3Aid" in url:
                return _DummyHTTPResponse({"meta": {"count": 25}})
            if "per-page=1" in url:
                return _DummyHTTPResponse({"meta": {"count": 1000}})
            if "works/https%3A//doi.org/" in url or "works/https://doi.org/" in url:
                return _DummyHTTPResponse({"id": "https://openalex.org/W99"})
            if "cites%3AW99" in url:
                return _DummyHTTPResponse(
                    {"results": [{"id": "https://openalex.org/W100", "display_name": "Citing Paper", "publication_year": 2026}]}
                )
            raise AssertionError(f"Unexpected URL: {url}")

        with patch("urllib.request.urlopen", side_effect=_dispatch):
            radar = gap_radar(["agentic workflows"], since_year=2022, country_code="ID")
            self.assertEqual(radar[0]["country_share_pct"], 2.5)
            snow = citation_snowball("10.1000/seed", direction="cited_by", limit=5)
            self.assertEqual(snow[0].title, "Citing Paper")


if __name__ == "__main__":
    unittest.main()
