"""DOI verification, retraction screening, open-access acquisition, and SHA-256 _manifest.json provenance."""
from __future__ import annotations

import hashlib
import json
import re
import threading
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sci_lit_harvester.connectors import (
    PaperRecord,
    TTL_META_SEC,
    clean_doi,
    clean_text,
    http_fetch,
    reconstruct_openalex_abstract,
)

MANIFEST_FILENAME = "_manifest.json"
MANIFEST_SCHEMA = "sci-agent-guard/manifest-1.0"
_MANIFEST_LOCK = threading.Lock()


def sha256_file(path: Path) -> str:
    """Compute lowercase SHA-256 hex digest of a file."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_slug(text: str, max_len: int = 64) -> str:
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "_", text).strip("._-")
    return (slug or "source")[:max_len]


def _has_retraction_update(message: dict[str, Any]) -> bool:
    for upd in message.get("update-to") or []:
        label = str(upd.get("type") or upd.get("label") or "").lower()
        if "retract" in label:
            return True
    return False


def check_retraction_status(doi: str, *, cache_dir: Path | None = None) -> dict[str, Any]:
    """Query OpenAlex work metadata for retraction status and open-access availability."""
    norm = clean_doi(doi)
    try:
        data = http_fetch(
            f"https://api.openalex.org/works/https://doi.org/{norm}",
            params={"select": "id,title,publication_year,cited_by_count,is_retracted,open_access,abstract_inverted_index"},
            cache_dir=cache_dir,
            cache_ttl=TTL_META_SEC if cache_dir else 0,
        )
        oa = data.get("open_access") or {}
        return {
            "found": True,
            "is_retracted": bool(data.get("is_retracted")),
            "cited_by_count": int(data.get("cited_by_count") or 0),
            "is_oa": bool(oa.get("is_oa")),
            "oa_url": oa.get("oa_url") or "",
            "abstract": reconstruct_openalex_abstract(data.get("abstract_inverted_index")),
            "openalex_id": data.get("id") or "",
        }
    except RuntimeError as exc:
        return {
            "found": False,
            "is_retracted": False,
            "cited_by_count": 0,
            "is_oa": False,
            "oa_url": "",
            "abstract": "",
            "error": str(exc),
        }


def verify_doi(doi: str, *, cache_dir: Path | None = None) -> dict[str, Any]:
    """Verify a DOI against Crossref Works and check OpenAlex retraction flags."""
    norm = clean_doi(doi)
    if not norm or "/" not in norm:
        raise ValueError(f"Invalid DOI format: '{doi}'")

    cr_msg: dict[str, Any] = {}
    cr_found = False
    try:
        cr = http_fetch(
            f"https://api.crossref.org/works/{urllib.parse.quote(norm, safe='/')}",
            cache_dir=cache_dir,
            cache_ttl=TTL_META_SEC if cache_dir else 0,
        )
        cr_msg = cr.get("message") or {}
        cr_found = bool(cr_msg)
    except RuntimeError:
        cr_found = False

    oa_info = check_retraction_status(norm, cache_dir=cache_dir)
    if not cr_found and not oa_info.get("found"):
        return {"found": False, "doi": norm, "retracted": False, "error": "DOI not found in Crossref or OpenAlex"}

    authors: list[str] = []
    for a in cr_msg.get("author") or []:
        full = f"{a.get('given', '')} {a.get('family', '')}".strip() or a.get("name", "")
        if full:
            authors.append(full)

    dp = (
        (cr_msg.get("published-print") or cr_msg.get("published-online") or cr_msg.get("created") or {}).get("date-parts")
        or [[None]]
    )
    year = dp[0][0] if dp and dp[0] else None
    title = clean_text((cr_msg.get("title") or [""])[0])
    venue = (cr_msg.get("container-title") or [""])[0] or ""
    retracted = bool(_has_retraction_update(cr_msg) or oa_info.get("is_retracted"))

    record = PaperRecord(
        title=title,
        authors=authors,
        year=int(year) if isinstance(year, int) else None,
        venue=venue,
        doi=norm,
        url=f"https://doi.org/{norm}",
        oa_url=str(oa_info.get("oa_url") or ""),
        abstract=clean_text(cr_msg.get("abstract")) or str(oa_info.get("abstract") or ""),
        cited_by=int(oa_info.get("cited_by_count") or 0),
        is_retracted=retracted,
        database="crossref+openalex",
    )
    return {
        "found": True,
        "doi": norm,
        "retracted": retracted,
        "record": record.to_dict(),
        "apa7": format_citation(record, style="apa7"),
        "bibtex": format_citation(record, style="bibtex"),
    }


def load_manifest(source_dir: Path, filename: str = MANIFEST_FILENAME) -> dict[str, Any]:
    """Load `_manifest.json` using the `sci-agent-guard/manifest-1.0` schema."""
    mpath = source_dir / filename
    if not mpath.is_file():
        return {"schema": MANIFEST_SCHEMA, "entries": {}}
    data = json.loads(mpath.read_text(encoding="utf-8-sig"))
    if not isinstance(data.get("entries"), dict):
        data["entries"] = {}
    if "schema" not in data:
        data["schema"] = MANIFEST_SCHEMA
    return data


def record_download(
    source_dir: Path,
    file_path: Path,
    *,
    source_url: str,
    doi: str = "",
    fetcher: str = "sci-lit-harvester",
    manifest_filename: str = MANIFEST_FILENAME,
) -> dict[str, Any]:
    """Atomically append/update a file SHA-256 record in `_manifest.json`."""
    source_dir.mkdir(parents=True, exist_ok=True)
    resolved = file_path.resolve()
    entry = {
        "filename": resolved.name,
        "sha256": sha256_file(resolved),
        "size_bytes": resolved.stat().st_size,
        "source_url": source_url,
        "doi": clean_doi(doi) if doi else "",
        "fetcher": fetcher,
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    with _MANIFEST_LOCK:
        manifest = load_manifest(source_dir, manifest_filename)
        manifest["entries"][resolved.name] = entry
        tmp_path = source_dir / f".{manifest_filename}.tmp"
        tmp_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp_path.replace(source_dir / manifest_filename)
    return entry


def verify_manifest(source_dir: Path, *, manifest_filename: str = MANIFEST_FILENAME, min_bytes: int = 64) -> dict[str, Any]:
    """Verify every non-manifest file in `source_dir` against `_manifest.json` SHA-256 hashes."""
    if not source_dir.is_dir():
        return {"ok": False, "error": f"Directory not found: {source_dir}", "verified_count": 0}
    manifest = load_manifest(source_dir, manifest_filename)
    entries = manifest.get("entries", {})
    disk_files = {
        p.name: p
        for p in sorted(source_dir.iterdir())
        if p.is_file() and p.name != manifest_filename and not p.name.startswith(".")
    }
    unmanifested = [name for name in sorted(disk_files) if name not in entries]
    corrupted: list[dict[str, str]] = []
    undersized: list[str] = []
    missing: list[str] = []
    verified_count = 0

    for name, meta in sorted(entries.items()):
        path = disk_files.get(name)
        if path is None:
            missing.append(name)
            continue
        actual_sha = sha256_file(path)
        if actual_sha != meta.get("sha256"):
            corrupted.append({"filename": name, "expected": str(meta.get("sha256", "")), "actual": actual_sha})
            continue
        if path.stat().st_size < min_bytes:
            undersized.append(name)
            continue
        verified_count += 1

    ok = not (unmanifested or corrupted or missing or undersized)
    return {
        "ok": ok,
        "verified_count": verified_count,
        "unmanifested": unmanifested,
        "corrupted": corrupted,
        "missing": missing,
        "undersized": undersized,
    }


def _epmc_xml_to_markdown(xml_text: str, *, doi: str, source_url: str) -> str:
    root = ET.fromstring(xml_text)
    paragraphs = [" ".join("".join(p.itertext()).split()) for p in root.iter("p")]
    paragraphs = [p for p in paragraphs if len(p) >= 20]
    if not paragraphs:
        return ""
    header = [f"# Full Text (`{doi}`)", f"- Source: {source_url}", ""]
    return "\n\n".join(header + paragraphs)


def fetch_fulltext(
    doi: str,
    out_dir: Path,
    *,
    allow_abstract_fallback: bool = False,
    cache_dir: Path | None = None,
) -> dict[str, Any]:
    """Acquire full text for a DOI into `out_dir` and log SHA-256 provenance in `_manifest.json`."""
    meta = verify_doi(doi, cache_dir=cache_dir)
    if not meta.get("found"):
        return {"ok": False, "doi": clean_doi(doi), "error": meta.get("error", "DOI lookup failed")}
    if meta.get("retracted"):
        return {"ok": False, "doi": meta["doi"], "retracted": True, "error": "Paper is flagged as retracted"}

    norm = meta["doi"]
    rec = meta["record"]
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = _safe_slug(norm)

    # 1) Europe PMC open-access XML when a PMCID is linked
    try:
        epmc = http_fetch(
            "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
            params={"query": f'DOI:"{norm}"', "format": "json", "pageSize": 1},
            cache_dir=cache_dir,
            cache_ttl=TTL_META_SEC if cache_dir else 0,
        )
        results = (epmc.get("resultList") or {}).get("result") or []
        pmcid = results[0].get("pmcid") if results else ""
        if pmcid:
            xml_url = f"https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML"
            xml_text = http_fetch(xml_url, as_json=False)
            md_text = _epmc_xml_to_markdown(xml_text, doi=norm, source_url=xml_url)
            if len(md_text) >= 200:
                target = out_dir / f"{slug}.md"
                target.write_text(md_text, encoding="utf-8")
                entry = record_download(out_dir, target, source_url=xml_url, doi=norm, fetcher="epmc-xml")
                return {"ok": True, "doi": norm, "fetcher": "epmc-xml", "file": str(target), "manifest_entry": entry}
    except Exception:
        pass

    # 2) Optional abstract fallback ONLY when explicitly requested (labeled abstract-only)
    if allow_abstract_fallback and rec.get("abstract"):
        target = out_dir / f"{slug}_abstract.md"
        body = (
            f"# {rec.get('title') or norm}\n"
            f"- Scope: abstract-only metadata fallback\n"
            f"- DOI: {norm}\n\n"
            f"## Abstract\n\n{rec['abstract']}\n"
        )
        target.write_text(body, encoding="utf-8")
        entry = record_download(out_dir, target, source_url=rec["url"], doi=norm, fetcher="abstract-only")
        return {"ok": True, "doi": norm, "fetcher": "abstract-only", "file": str(target), "manifest_entry": entry}

    return {"ok": False, "doi": norm, "error": "No open-access full-text XML available via automated connector"}


def quote_search(source_dir: Path, pattern: str, *, regex: bool = False, context_chars: int = 120) -> list[dict[str, Any]]:
    """Search archived source files on disk for verbatim quote snippets with file/page metadata."""
    if not source_dir.is_dir():
        return []
    flags = re.I
    compiled = re.compile(pattern if regex else re.escape(pattern), flags)
    hits: list[dict[str, Any]] = []
    for path in sorted(source_dir.iterdir()):
        if not path.is_file() or path.name == MANIFEST_FILENAME or path.suffix.lower() not in {".md", ".txt", ".json"}:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for m in compiled.finditer(text):
            start = max(0, m.start() - context_chars)
            end = min(len(text), m.end() + context_chars)
            prefix = text[: m.start()]
            page_markers = re.findall(r"<!--\s*page[:\s]+(\d+)\s*-->", prefix, re.I)
            hits.append(
                {
                    "filename": path.name,
                    "page": int(page_markers[-1]) if page_markers else None,
                    "match": m.group(0),
                    "snippet": re.sub(r"\s+", " ", text[start:end]).strip(),
                }
            )
    return hits


def format_citation(record: PaperRecord | dict[str, Any], *, style: str = "apa7") -> str:
    """Format a PaperRecord or dict into APA 7, IEEE, or BibTeX."""
    rec = record if isinstance(record, PaperRecord) else PaperRecord(**{k: v for k, v in record.items() if k in PaperRecord.__dataclass_fields__})
    authors = rec.authors or ["Unknown Author"]
    year = str(rec.year) if rec.year else "n.d."
    doi_url = f"https://doi.org/{rec.doi}" if rec.doi else rec.url

    if style == "apa7":
        author_str = ", ".join(authors[:6]) + (", et al." if len(authors) > 6 else "")
        venue_part = f" *{rec.venue}*." if rec.venue else ""
        return f"{author_str} ({year}). {rec.title}.{venue_part} {doi_url}".strip()

    if style == "ieee":
        author_str = ", ".join(authors[:3]) + (" et al." if len(authors) > 3 else "")
        venue_part = f" *{rec.venue}*," if rec.venue else ""
        return f'{author_str}, "{rec.title},"{venue_part} {year}. {doi_url}'.strip()

    if style == "bibtex":
        first_last = re.sub(r"[^a-zA-Z0-9]", "", authors[0].split()[-1].lower()) if authors else "unknown"
        cite_key = f"{first_last}{year}"
        bib_authors = " and ".join(authors)
        lines = [
            f"@article{{{cite_key},",
            f"  author  = {{{bib_authors}}},",
            f"  title   = {{{rec.title}}},",
            f"  journal = {{{rec.venue or 'Preprint'}}},",
            f"  year    = {{{year}}},",
        ]
        if rec.doi:
            lines.append(f"  doi     = {{{rec.doi}}},")
        elif rec.url:
            lines.append(f"  url     = {{{rec.url}}},")
        lines.append("}")
        return "\n".join(lines)

    raise ValueError(f"Unsupported style '{style}'. Choose 'apa7', 'ieee', or 'bibtex'.")
