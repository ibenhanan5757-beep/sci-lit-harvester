"""OpenAlex bibliometrics: topic publication gap radar and citation snowballing."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from sci_lit_harvester.connectors import PaperRecord, TTL_SEARCH_SEC, clean_doi, http_fetch, parse_openalex_work


def _resolve_openalex_work_id(doi_or_id: str, *, cache_dir: Path | None = None) -> str:
    cleaned = doi_or_id.strip()
    if cleaned.startswith("https://openalex.org/W") or (cleaned.startswith("W") and cleaned[1:].isdigit()):
        return cleaned.rsplit("/", 1)[-1]
    doi = clean_doi(cleaned)
    work = http_fetch(
        f"https://api.openalex.org/works/https://doi.org/{doi}",
        params={"select": "id,title,publication_year,referenced_works"},
        cache_dir=cache_dir,
        cache_ttl=TTL_SEARCH_SEC if cache_dir else 0,
    )
    wid = str(work.get("id") or "")
    if not wid:
        raise RuntimeError(f"Could not resolve OpenAlex work ID for '{doi_or_id}'")
    return wid.rsplit("/", 1)[-1]


def gap_radar(
    topics: list[str],
    *,
    since_year: int = 2020,
    country_code: str = "ID",
    cache_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Compare global vs. national (e.g., ID) OpenAlex publication counts per topic."""
    rows: list[dict[str, Any]] = []
    cc = country_code.strip().lower()
    for raw_topic in topics:
        topic = raw_topic.strip()
        if not topic:
            continue
        global_res = http_fetch(
            "https://api.openalex.org/works",
            params={"search": topic, "filter": f"from_publication_date:{since_year}-01-01", "per-page": 1},
            cache_dir=cache_dir,
            cache_ttl=TTL_SEARCH_SEC if cache_dir else 0,
        )
        local_res = http_fetch(
            "https://api.openalex.org/works",
            params={
                "search": topic,
                "filter": f"from_publication_date:{since_year}-01-01,authorships.countries:{cc}",
                "per-page": 1,
            },
            cache_dir=cache_dir,
            cache_ttl=TTL_SEARCH_SEC if cache_dir else 0,
        )
        g_count = int((global_res.get("meta") or {}).get("count") or 0)
        l_count = int((local_res.get("meta") or {}).get("count") or 0)
        share_pct = round((100.0 * l_count / g_count), 3) if g_count > 0 else 0.0
        rows.append(
            {
                "topic": topic,
                "since_year": since_year,
                "country_code": cc.upper(),
                "global_count": g_count,
                "country_count": l_count,
                "country_share_pct": share_pct,
            }
        )
    return rows


def citation_snowball(
    doi_or_id: str,
    *,
    direction: str = "cited_by",
    limit: int = 10,
    since_year: int | None = None,
    cache_dir: Path | None = None,
) -> list[PaperRecord]:
    """Traverse citing works (`cited_by`), referenced works (`references`), or related works."""
    if direction not in {"cited_by", "references", "related"}:
        raise ValueError("direction must be 'cited_by', 'references', or 'related'")

    wid = _resolve_openalex_work_id(doi_or_id, cache_dir=cache_dir)
    per_page = max(1, min(limit, 50))
    if direction == "cited_by":
        flt = f"cites:{wid}" + (f",from_publication_date:{since_year}-01-01" if since_year else "")
        data = http_fetch(
            "https://api.openalex.org/works",
            params={"filter": flt, "sort": "cited_by_count:desc", "per-page": per_page},
            cache_dir=cache_dir,
            cache_ttl=TTL_SEARCH_SEC if cache_dir else 0,
        )
        return [parse_openalex_work(w) for w in (data.get("results") or [])[:limit]]

    seed = http_fetch(
        f"https://api.openalex.org/works/{wid}",
        params={"select": "id,referenced_works,related_works"},
        cache_dir=cache_dir,
        cache_ttl=TTL_SEARCH_SEC if cache_dir else 0,
    )
    key = "referenced_works" if direction == "references" else "related_works"
    target_ids = [str(x).rsplit("/", 1)[-1] for x in (seed.get(key) or [])[:per_page]]
    if not target_ids:
        return []
    flt = f"ids.openalex:{'|'.join(target_ids)}" + (f",from_publication_date:{since_year}-01-01" if since_year else "")
    data = http_fetch(
        "https://api.openalex.org/works",
        params={"filter": flt, "sort": "cited_by_count:desc", "per-page": per_page},
        cache_dir=cache_dir,
        cache_ttl=TTL_SEARCH_SEC if cache_dir else 0,
    )
    return [parse_openalex_work(w) for w in (data.get("results") or [])[:limit]]
