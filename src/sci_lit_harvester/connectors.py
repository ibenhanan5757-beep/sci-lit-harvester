"""Pure-stdlib multi-database scholarly retrieval adapters, polite rate limiter, and SHA-256 disk cache."""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

DEFAULT_UA = "sci-lit-harvester/1.0 (https://github.com/ibenhanan5757-beep/sci-lit-harvester)"
TTL_SEARCH_SEC = 7 * 86400
TTL_META_SEC = 30 * 86400

_DOMAIN_LOCK = threading.Lock()
_LAST_HIT: dict[str, float] = {}
_OPENALEX_LOCK = threading.Lock()
_OPENALEX_EXHAUSTED = False


@dataclass(slots=True)
class PaperRecord:
    """Normalized scholarly record returned across database connectors."""

    title: str
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    venue: str = ""
    doi: str = ""
    url: str = ""
    oa_url: str = ""
    abstract: str = ""
    cited_by: int = 0
    is_retracted: bool = False
    database: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def reset_rate_limit_state() -> None:
    """Reset in-memory OpenAlex quota state (used in offline tests)."""
    global _OPENALEX_EXHAUSTED
    with _OPENALEX_LOCK:
        _OPENALEX_EXHAUSTED = False


def clean_text(raw: str | None) -> str:
    """Collapse XML/HTML markup and whitespace into plain single-line text."""
    if not raw:
        return ""
    stripped = re.sub(r"<[^>]+>", " ", html.unescape(raw))
    return re.sub(r"\s+", " ", stripped).strip()


def clean_doi(raw: str | None) -> str:
    """Extract canonical lowercase DOI string without resolver URL prefix."""
    text = (raw or "").strip()
    text = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", text, flags=re.I)
    text = re.sub(r"^doi:\s*", "", text, flags=re.I)
    return text.rstrip(".,;)> ").lower()


def reconstruct_openalex_abstract(inverted_index: dict[str, list[int]] | None) -> str:
    """Reconstruct readable abstract prose from an OpenAlex abstract_inverted_index."""
    if not isinstance(inverted_index, dict) or not inverted_index:
        return ""
    pairs: list[tuple[int, str]] = []
    for word, positions in inverted_index.items():
        if isinstance(positions, list):
            for pos in positions:
                if isinstance(pos, int):
                    pairs.append((pos, str(word)))
    pairs.sort(key=lambda item: item[0])
    return " ".join(word for _, word in pairs).strip()


def _track_openalex_headers(headers: Any) -> None:
    """Stop issuing redundant OpenAlex requests once rate-limit headers hit zero."""
    global _OPENALEX_EXHAUSTED
    if not headers:
        return
    lower = {str(k).lower(): str(v).strip() for k, v in headers.items()}
    rem = lower.get("x-ratelimit-remaining")
    one = lower.get("x-ratelimit-onetime-remaining")
    if rem is None and one is None:
        return
    try:
        r_val = int(rem) if rem is not None else 0
        o_val = int(one) if one is not None else 0
    except ValueError:
        return
    if r_val <= 0 and o_val <= 0:
        with _OPENALEX_LOCK:
            _OPENALEX_EXHAUSTED = True


def _polite_throttle(url: str, min_interval: float = 0.15) -> None:
    host = urllib.parse.urlparse(url).netloc.lower()
    if not host or min_interval <= 0:
        return
    with _DOMAIN_LOCK:
        now = time.monotonic()
        last = _LAST_HIT.get(host, 0.0)
        wait = min_interval - (now - last)
        if wait > 0:
            time.sleep(wait)
        _LAST_HIT[host] = time.monotonic()


def http_fetch(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    as_json: bool = True,
    timeout: float = 20.0,
    cache_dir: Path | None = None,
    cache_ttl: int = 0,
    email: str | None = None,
    min_interval: float = 0.0,
) -> Any:
    """Fetch remote JSON or text via stdlib urllib with optional disk caching and quota guard."""
    final_params = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
    is_openalex = url.startswith(("https://api.openalex.org", "https://content.openalex.org"))
    if is_openalex:
        with _OPENALEX_LOCK:
            if _OPENALEX_EXHAUSTED:
                raise RuntimeError("OpenAlex quota exhausted for this session (x-ratelimit-remaining=0).")
        api_key = os.environ.get("OPENALEX_API_KEY", "").strip()
        if api_key and "api_key" not in final_params:
            final_params["api_key"] = api_key
        mailto = (email or os.environ.get("SCI_LIT_EMAIL", "")).strip()
        if mailto and "mailto" not in final_params:
            final_params["mailto"] = mailto

    full_url = url
    if final_params:
        sep = "&" if "?" in url else "?"
        full_url = f"{url}{sep}{urllib.parse.urlencode(final_params)}"

    cache_path: Path | None = None
    if cache_dir is not None and cache_ttl > 0:
        cache_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(full_url.encode("utf-8")).hexdigest()[:24]
        ext = "json" if as_json else "txt"
        cache_path = cache_dir / f"{digest}.{ext}"
        if cache_path.is_file() and (time.time() - cache_path.stat().st_mtime) < cache_ttl:
            raw_cached = cache_path.read_text(encoding="utf-8", errors="replace")
            return json.loads(raw_cached) if as_json else raw_cached

    _polite_throttle(full_url, min_interval=min_interval)

    headers = {
        "User-Agent": DEFAULT_UA,
        "Accept": "application/json" if as_json else "*/*",
    }
    s2_key = (os.environ.get("SEMANTIC_SCHOLAR_API_KEY") or os.environ.get("S2_API_KEY") or "").strip()
    if s2_key and url.startswith("https://api.semanticscholar.org"):
        headers["x-api-key"] = s2_key

    req = urllib.request.Request(full_url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if is_openalex:
                _track_openalex_headers(getattr(resp, "headers", None))
            raw_bytes = resp.read()
    except urllib.error.HTTPError as exc:
        if is_openalex:
            _track_openalex_headers(getattr(exc, "headers", None))
        raise RuntimeError(f"HTTP {exc.code} fetching {url}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error fetching {url}: {exc.reason}") from exc

    text = raw_bytes.decode("utf-8", errors="replace")
    if cache_path is not None:
        cache_path.write_text(text, encoding="utf-8")
    return json.loads(text) if as_json else text


def parse_openalex_work(work: dict[str, Any]) -> PaperRecord:
    """Convert an OpenAlex work JSON object into a normalized PaperRecord."""
    authorships = work.get("authorships") or []
    authors = [
        (a.get("author") or {}).get("display_name", "").strip()
        for a in authorships
        if (a.get("author") or {}).get("display_name")
    ]
    loc = work.get("primary_location") or {}
    source = (loc.get("source") or {}).get("display_name", "")
    oa = work.get("open_access") or {}
    doi = clean_doi(work.get("doi"))
    return PaperRecord(
        title=clean_text(work.get("display_name") or work.get("title")),
        authors=authors,
        year=work.get("publication_year"),
        venue=source,
        doi=doi,
        url=work.get("id") or (f"https://doi.org/{doi}" if doi else ""),
        oa_url=oa.get("oa_url") or loc.get("pdf_url") or "",
        abstract=reconstruct_openalex_abstract(work.get("abstract_inverted_index")),
        cited_by=int(work.get("cited_by_count") or 0),
        is_retracted=bool(work.get("is_retracted")),
        database="openalex",
    )


def search_openalex(
    query: str,
    limit: int = 5,
    *,
    since_year: int | None = None,
    oa_only: bool = False,
    country_code: str | None = None,
    sort: str = "relevance",
    cache_dir: Path | None = None,
) -> list[PaperRecord]:
    """Query OpenAlex works endpoint with optional year, OA, and country filters."""
    filters: list[str] = ["type:article|preprint|review|book-chapter"]
    if since_year:
        filters.append(f"from_publication_date:{since_year}-01-01")
    if oa_only:
        filters.append("is_oa:true")
    if country_code:
        filters.append(f"authorships.countries:{country_code.strip().lower()}")
    sort_map = {
        "relevance": "relevance_score:desc",
        "citations": "cited_by_count:desc",
        "newest": "publication_date:desc",
    }
    data = http_fetch(
        "https://api.openalex.org/works",
        params={
            "search": query,
            "per-page": max(1, min(limit, 50)),
            "filter": ",".join(filters),
            "sort": sort_map.get(sort, "relevance_score:desc"),
        },
        cache_dir=cache_dir,
        cache_ttl=TTL_SEARCH_SEC if cache_dir else 0,
    )
    return [parse_openalex_work(w) for w in (data.get("results") or [])[:limit]]


def search_arxiv(
    query: str,
    limit: int = 5,
    *,
    since_year: int | None = None,
    oa_only: bool = False,
    cache_dir: Path | None = None,
) -> list[PaperRecord]:
    """Query arXiv Atom feed API and normalize entries."""
    del oa_only
    raw_xml = http_fetch(
        "https://export.arxiv.org/api/query",
        params={"search_query": f"all:{query}", "start": 0, "max_results": max(1, min(limit, 50)), "sortBy": "relevance"},
        as_json=False,
        cache_dir=cache_dir,
        cache_ttl=TTL_SEARCH_SEC if cache_dir else 0,
    )
    ns = {"a": "http://www.w3.org/2005/Atom"}
    root = ET.fromstring(raw_xml)
    records: list[PaperRecord] = []
    for entry in root.findall("a:entry", ns):
        published = (entry.findtext("a:published", "", ns) or "")[:4]
        year = int(published) if published.isdigit() else None
        if since_year and year and year < since_year:
            continue
        entry_id = (entry.findtext("a:id", "", ns) or "").strip()
        arxiv_id = entry_id.rsplit("/", 1)[-1].split("v")[0] if "/" in entry_id else ""
        doi = f"10.48550/arxiv.{arxiv_id}" if arxiv_id else ""
        authors = [clean_text(a.findtext("a:name", "", ns)) for a in entry.findall("a:author", ns)]
        records.append(
            PaperRecord(
                title=clean_text(entry.findtext("a:title", "", ns)),
                authors=[a for a in authors if a],
                year=year,
                venue="arXiv",
                doi=doi,
                url=entry_id,
                oa_url=f"https://arxiv.org/pdf/{arxiv_id}" if arxiv_id else entry_id,
                abstract=clean_text(entry.findtext("a:summary", "", ns)),
                database="arxiv",
            )
        )
        if len(records) >= limit:
            break
    return records


def search_europepmc(
    query: str,
    limit: int = 5,
    *,
    since_year: int | None = None,
    oa_only: bool = False,
    cache_dir: Path | None = None,
) -> list[PaperRecord]:
    """Query Europe PMC REST search service."""
    q = query.strip()
    if since_year:
        q += f" AND PUB_YEAR:[{since_year} TO 3000]"
    if oa_only:
        q += " AND OPEN_ACCESS:y"
    data = http_fetch(
        "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
        params={"query": q, "format": "json", "pageSize": max(1, min(limit, 50)), "resultType": "core"},
        cache_dir=cache_dir,
        cache_ttl=TTL_SEARCH_SEC if cache_dir else 0,
    )
    records: list[PaperRecord] = []
    for item in ((data.get("resultList") or {}).get("result") or [])[:limit]:
        pmcid = item.get("pmcid") or ""
        doi = clean_doi(item.get("doi"))
        authors_raw = item.get("authorString") or ""
        authors = [a.strip() for a in authors_raw.split(",") if a.strip()]
        yr_str = str(item.get("pubYear") or "")
        records.append(
            PaperRecord(
                title=clean_text(item.get("title")),
                authors=authors,
                year=int(yr_str) if yr_str.isdigit() else None,
                venue=item.get("journalTitle") or "",
                doi=doi,
                url=f"https://europepmc.org/article/PMC/{pmcid}" if pmcid else (f"https://doi.org/{doi}" if doi else ""),
                oa_url=f"https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML" if pmcid else "",
                abstract=clean_text(item.get("abstractText")),
                cited_by=int(item.get("citedByCount") or 0),
                database="europepmc",
            )
        )
    return records


def search_pubmed(
    query: str,
    limit: int = 5,
    *,
    since_year: int | None = None,
    oa_only: bool = False,
    cache_dir: Path | None = None,
) -> list[PaperRecord]:
    """Query NCBI PubMed via E-utilities (`esearch` + `esummary`)."""
    del oa_only
    term = query + (f" AND {since_year}:3000[dp]" if since_year else "")
    es = http_fetch(
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
        params={"db": "pubmed", "term": term, "retmode": "json", "retmax": max(1, min(limit, 50))},
        cache_dir=cache_dir,
        cache_ttl=TTL_SEARCH_SEC if cache_dir else 0,
    )
    ids = (es.get("esearchresult") or {}).get("idlist") or []
    if not ids:
        return []
    sm = http_fetch(
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi",
        params={"db": "pubmed", "id": ",".join(ids[:limit]), "retmode": "json"},
        cache_dir=cache_dir,
        cache_ttl=TTL_SEARCH_SEC if cache_dir else 0,
    )
    res_map = sm.get("result") or {}
    records: list[PaperRecord] = []
    for pmid in ids[:limit]:
        item = res_map.get(str(pmid))
        if not isinstance(item, dict):
            continue
        doi = ""
        for aid in item.get("articleids") or []:
            if aid.get("idtype") == "doi":
                doi = clean_doi(aid.get("value"))
                break
        yr_m = re.search(r"\b(19|20)\d{2}\b", str(item.get("pubdate") or ""))
        records.append(
            PaperRecord(
                title=clean_text(item.get("title")),
                authors=[a.get("name", "") for a in (item.get("authors") or []) if a.get("name")],
                year=int(yr_m.group(0)) if yr_m else None,
                venue=item.get("fulljournalname") or item.get("source") or "",
                doi=doi,
                url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                database="pubmed",
            )
        )
    return records


def search_crossref(
    query: str,
    limit: int = 5,
    *,
    since_year: int | None = None,
    oa_only: bool = False,
    cache_dir: Path | None = None,
) -> list[PaperRecord]:
    """Query Crossref Works API."""
    del oa_only
    params: dict[str, Any] = {"query": query, "rows": max(1, min(limit, 50))}
    if since_year:
        params["filter"] = f"from-pub-date:{since_year}-01-01"
    data = http_fetch(
        "https://api.crossref.org/works",
        params=params,
        cache_dir=cache_dir,
        cache_ttl=TTL_SEARCH_SEC if cache_dir else 0,
    )
    records: list[PaperRecord] = []
    for item in ((data.get("message") or {}).get("items") or [])[:limit]:
        doi = clean_doi(item.get("DOI"))
        date_parts = (
            (item.get("published-print") or item.get("published-online") or item.get("created") or {}).get("date-parts")
            or [[None]]
        )
        year = date_parts[0][0] if date_parts and date_parts[0] else None
        authors = []
        for a in item.get("author") or []:
            full = f"{a.get('given', '')} {a.get('family', '')}".strip() or a.get("name", "")
            if full:
                authors.append(full)
        records.append(
            PaperRecord(
                title=clean_text((item.get("title") or [""])[0]),
                authors=authors,
                year=int(year) if isinstance(year, int) else None,
                venue=((item.get("container-title") or [""])[0] or ""),
                doi=doi,
                url=f"https://doi.org/{doi}" if doi else "",
                abstract=clean_text(item.get("abstract")),
                cited_by=int(item.get("is-referenced-by-count") or 0),
                database="crossref",
            )
        )
    return records


def search_semantic_scholar(
    query: str,
    limit: int = 5,
    *,
    since_year: int | None = None,
    oa_only: bool = False,
    cache_dir: Path | None = None,
) -> list[PaperRecord]:
    """Query Semantic Scholar Graph API."""
    params: dict[str, Any] = {
        "query": query,
        "limit": max(1, min(limit, 50)),
        "fields": "title,authors,year,venue,externalIds,openAccessPdf,abstract,citationCount,url",
    }
    if since_year:
        params["year"] = f"{since_year}-"
    if oa_only:
        params["openAccessPdf"] = ""
    data = http_fetch(
        "https://api.semanticscholar.org/graph/v1/paper/search",
        params=params,
        cache_dir=cache_dir,
        cache_ttl=TTL_SEARCH_SEC if cache_dir else 0,
    )
    records: list[PaperRecord] = []
    for item in (data.get("data") or [])[:limit]:
        ext = item.get("externalIds") or {}
        oa_pdf = (item.get("openAccessPdf") or {}).get("url") or ""
        records.append(
            PaperRecord(
                title=clean_text(item.get("title")),
                authors=[a.get("name", "") for a in (item.get("authors") or []) if a.get("name")],
                year=item.get("year"),
                venue=item.get("venue") or "",
                doi=clean_doi(ext.get("DOI")),
                url=item.get("url") or "",
                oa_url=oa_pdf,
                abstract=clean_text(item.get("abstract")),
                cited_by=int(item.get("citationCount") or 0),
                database="semantic_scholar",
            )
        )
    return records


def search_doaj(
    query: str,
    limit: int = 5,
    *,
    since_year: int | None = None,
    oa_only: bool = True,
    cache_dir: Path | None = None,
) -> list[PaperRecord]:
    """Query Directory of Open Access Journals (DOAJ) article search API."""
    del oa_only
    q_enc = urllib.parse.quote(query.strip(), safe="")
    data = http_fetch(
        f"https://doaj.org/api/search/articles/{q_enc}",
        params={"pageSize": max(limit, 20) if since_year else limit},
        cache_dir=cache_dir,
        cache_ttl=TTL_SEARCH_SEC if cache_dir else 0,
    )
    records: list[PaperRecord] = []
    for item in data.get("results") or []:
        bib = item.get("bibjson") or {}
        yr_raw = str(bib.get("year") or "")
        year = int(yr_raw) if yr_raw.isdigit() else None
        if since_year and year and year < since_year:
            continue
        doi = ""
        for ident in bib.get("identifier") or []:
            if ident.get("type") == "doi":
                doi = clean_doi(ident.get("id"))
                break
        links = bib.get("link") or []
        url = links[0].get("url", "") if links else ""
        records.append(
            PaperRecord(
                title=clean_text(bib.get("title")),
                authors=[a.get("name", "") for a in (bib.get("author") or []) if a.get("name")],
                year=year,
                venue=(bib.get("journal") or {}).get("title") or "",
                doi=doi,
                url=url or (f"https://doi.org/{doi}" if doi else ""),
                oa_url=url,
                abstract=clean_text(bib.get("abstract")),
                database="doaj",
            )
        )
        if len(records) >= limit:
            break
    return records


def search_openfda_recalls(drug_name: str, limit: int = 5, *, cache_dir: Path | None = None) -> list[dict[str, Any]]:
    """Query openFDA drug enforcement reports."""
    q = urllib.parse.quote(f'"{drug_name.strip()}"')
    data = http_fetch(
        f"https://api.fda.gov/drug/enforcement.json?search=product_description:{q}&limit={max(1, min(limit, 20))}",
        cache_dir=cache_dir,
        cache_ttl=TTL_SEARCH_SEC if cache_dir else 0,
    )
    return [
        {
            "report_date": r.get("report_date", ""),
            "classification": r.get("classification", ""),
            "status": r.get("status", ""),
            "reason_for_recall": clean_text(r.get("reason_for_recall")),
            "recalling_firm": r.get("recalling_firm", ""),
        }
        for r in (data.get("results") or [])[:limit]
    ]


def search_clinical_trials(query: str, limit: int = 5, *, cache_dir: Path | None = None) -> list[dict[str, Any]]:
    """Query ClinicalTrials.gov v2 REST API for registered studies."""
    data = http_fetch(
        "https://clinicaltrials.gov/api/v2/studies",
        params={"query.term": query, "pageSize": max(1, min(limit, 25))},
        cache_dir=cache_dir,
        cache_ttl=TTL_SEARCH_SEC if cache_dir else 0,
    )
    out: list[dict[str, Any]] = []
    for s in (data.get("studies") or [])[:limit]:
        proto = s.get("protocolSection") or {}
        ident = proto.get("identificationModule") or {}
        status = proto.get("statusModule") or {}
        out.append(
            {
                "nct_id": ident.get("nctId", ""),
                "title": clean_text(ident.get("briefTitle")),
                "status": status.get("overallStatus", ""),
                "start_date": (status.get("startDateStruct") or {}).get("date", ""),
                "url": f"https://clinicaltrials.gov/study/{ident.get('nctId', '')}" if ident.get("nctId") else "",
            }
        )
    return out


DATABASE_ADAPTERS: dict[str, Callable[..., list[PaperRecord]]] = {
    "openalex": search_openalex,
    "arxiv": search_arxiv,
    "europepmc": search_europepmc,
    "pubmed": search_pubmed,
    "crossref": search_crossref,
    "semantic": search_semantic_scholar,
    "doaj": search_doaj,
}


def search_literature(
    query: str,
    *,
    databases: list[str] | None = None,
    limit: int = 5,
    since_year: int | None = None,
    oa_only: bool = False,
    country_code: str | None = None,
    cache_dir: Path | None = None,
) -> list[PaperRecord]:
    """Search one or more supported scholarly databases and deduplicate by normalized DOI/title."""
    targets = databases or ["openalex"]
    seen_keys: set[str] = set()
    merged: list[PaperRecord] = []

    for db_name in targets:
        fn = DATABASE_ADAPTERS.get(db_name.lower())
        if fn is None:
            raise ValueError(f"Unsupported database '{db_name}'. Choices: {sorted(DATABASE_ADAPTERS)}")
        kwargs: dict[str, Any] = {
            "since_year": since_year,
            "oa_only": oa_only,
            "cache_dir": cache_dir,
        }
        if db_name.lower() == "openalex" and country_code:
            kwargs["country_code"] = country_code
        for rec in fn(query, limit=limit, **kwargs):
            key = rec.doi or re.sub(r"\W+", "", rec.title.lower())
            if key and key in seen_keys:
                continue
            if key:
                seen_keys.add(key)
            merged.append(rec)
    return merged
