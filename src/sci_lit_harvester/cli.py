"""Command-line interface (`sci-lit`) for sci-lit-harvester."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from sci_lit_harvester.acquisition import (
    fetch_fulltext,
    format_citation,
    quote_search,
    verify_doi,
    verify_manifest,
)
from sci_lit_harvester.bibliometrics import citation_snowball, gap_radar
from sci_lit_harvester.connectors import (
    DATABASE_ADAPTERS,
    search_clinical_trials,
    search_literature,
    search_openfda_recalls,
)
from sci_lit_harvester.exact_verify import (
    compute_ph,
    compute_quadratic,
    compute_stoichiometry,
    safe_eval_math,
)
from sci_lit_harvester.pdf_extract import extract_pdf_pages, format_pages_markdown


def _print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sci-lit",
        description="Zero-dependency scholarly literature harvester, provenance ledger, and exact verifier.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_search = sub.add_parser("search", help="Query one or more public scholarly databases.")
    p_search.add_argument("query")
    p_search.add_argument("--db", default="openalex", help=f"Comma-separated DBs ({','.join(sorted(DATABASE_ADAPTERS))})")
    p_search.add_argument("--limit", type=int, default=5)
    p_search.add_argument("--since", type=int, default=None)
    p_search.add_argument("--oa", action="store_true")
    p_search.add_argument("--country", default=None, help="ISO-2 author country filter (OpenAlex, e.g. ID)")

    p_radar = sub.add_parser("gap-radar", help="Compare global vs national OpenAlex volume across topics.")
    p_radar.add_argument("topics", help="Semicolon-separated topics")
    p_radar.add_argument("--since", type=int, default=2020)
    p_radar.add_argument("--country", default="ID")

    p_snow = sub.add_parser("snowball", help="Traverse OpenAlex citations, references, or related works.")
    p_snow.add_argument("target", help="DOI or OpenAlex work ID")
    p_snow.add_argument("--direction", choices=["cited_by", "references", "related"], default="cited_by")
    p_snow.add_argument("--limit", type=int, default=10)
    p_snow.add_argument("--since", type=int, default=None)

    p_doi = sub.add_parser("verify-doi", help="Verify DOI metadata and retraction status via Crossref + OpenAlex.")
    p_doi.add_argument("doi")

    p_fetch = sub.add_parser("fetch-oa", help="Acquire OA full text and record SHA-256 in _manifest.json.")
    p_fetch.add_argument("doi")
    p_fetch.add_argument("--out", required=True, help="Output source directory")
    p_fetch.add_argument("--allow-abstract", action="store_true")

    p_man = sub.add_parser("verify-manifest", help="Audit all files in a source directory against _manifest.json.")
    p_man.add_argument("source_dir")
    p_man.add_argument("--min-bytes", type=int, default=64)

    p_quote = sub.add_parser("quote-search", help="Search local archived texts for verbatim quote matches.")
    p_quote.add_argument("source_dir")
    p_quote.add_argument("pattern")
    p_quote.add_argument("--regex", action="store_true")

    p_bib = sub.add_parser("format-bib", help="Format verified DOI into APA 7, IEEE, or BibTeX.")
    p_bib.add_argument("doi")
    p_bib.add_argument("--style", choices=["apa7", "ieee", "bibtex"], default="apa7")

    p_fda = sub.add_parser("openfda", help="Query openFDA drug enforcement reports.")
    p_fda.add_argument("drug_name")
    p_fda.add_argument("--limit", type=int, default=5)

    p_ct = sub.add_parser("clinical-trials", help="Query ClinicalTrials.gov v2 studies.")
    p_ct.add_argument("query")
    p_ct.add_argument("--limit", type=int, default=5)

    p_pdf = sub.add_parser("extract-pdf", help="Extract page-exact text and URIs from a local PDF.")
    p_pdf.add_argument("pdf_path")
    p_pdf.add_argument("--pages", default=None, help="Page or range (e.g. 3-5)")
    p_pdf.add_argument("--markdown", action="store_true")

    p_eval = sub.add_parser("exact-eval", help="Safely evaluate mathematical expression via AST whitelist.")
    p_eval.add_argument("expression")

    p_sto = sub.add_parser("stoich", help="Compute exact rational moles, molarity, and limiting reagent.")
    p_sto.add_argument("--mass", type=float, required=True)
    p_sto.add_argument("--molar-mass", type=float, required=True)
    p_sto.add_argument("--volume-l", type=float, default=None)
    p_sto.add_argument("--mass2", type=float, default=None)
    p_sto.add_argument("--molar-mass2", type=float, default=None)
    p_sto.add_argument("--coeff1", type=int, default=1)
    p_sto.add_argument("--coeff2", type=int, default=1)

    p_ph = sub.add_parser("ph", help="Compute exact pH/pOH for strong or weak acids and bases.")
    p_ph.add_argument("--kind", required=True, choices=["strong-acid", "strong-base", "weak-acid", "weak-base"])
    p_ph.add_argument("--molarity", type=float, required=True)
    p_ph.add_argument("--valence", type=int, default=1)
    p_ph.add_argument("--ka", type=float, default=None)
    p_ph.add_argument("--kb", type=float, default=None)

    p_qd = sub.add_parser("quadratic", help="Solve quadratic equation a*x^2 + b*x + c = 0.")
    p_qd.add_argument("--a", type=float, required=True)
    p_qd.add_argument("--b", type=float, required=True)
    p_qd.add_argument("--c", type=float, required=True)

    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.cmd == "search":
            dbs = [d.strip() for d in args.db.split(",") if d.strip()]
            res = search_literature(
                args.query,
                databases=dbs,
                limit=args.limit,
                since_year=args.since,
                oa_only=args.oa,
                country_code=args.country,
            )
            _print_json([r.to_dict() for r in res])
        elif args.cmd == "gap-radar":
            _print_json(gap_radar(args.topics.split(";"), since_year=args.since, country_code=args.country))
        elif args.cmd == "snowball":
            res = citation_snowball(args.target, direction=args.direction, limit=args.limit, since_year=args.since)
            _print_json([r.to_dict() for r in res])
        elif args.cmd == "verify-doi":
            _print_json(verify_doi(args.doi))
        elif args.cmd == "fetch-oa":
            res = fetch_fulltext(args.doi, Path(args.out), allow_abstract_fallback=args.allow_abstract)
            _print_json(res)
            return 0 if res.get("ok") else 1
        elif args.cmd == "verify-manifest":
            res = verify_manifest(Path(args.source_dir), min_bytes=args.min_bytes)
            _print_json(res)
            return 0 if res.get("ok") else 1
        elif args.cmd == "quote-search":
            _print_json(quote_search(Path(args.source_dir), args.pattern, regex=args.regex))
        elif args.cmd == "format-bib":
            info = verify_doi(args.doi)
            if not info.get("found"):
                _print_json(info)
                return 1
            print(format_citation(info["record"], style=args.style))
        elif args.cmd == "openfda":
            _print_json(search_openfda_recalls(args.drug_name, limit=args.limit))
        elif args.cmd == "clinical-trials":
            _print_json(search_clinical_trials(args.query, limit=args.limit))
        elif args.cmd == "extract-pdf":
            extracted = extract_pdf_pages(Path(args.pdf_path), page_range=args.pages)
            if args.markdown:
                print(format_pages_markdown(extracted))
            else:
                _print_json(extracted)
        elif args.cmd == "exact-eval":
            _print_json(safe_eval_math(args.expression))
        elif args.cmd == "stoich":
            _print_json(
                compute_stoichiometry(
                    args.mass,
                    args.molar_mass,
                    volume_l=args.volume_l,
                    mass2_g=args.mass2,
                    molar_mass2=args.molar_mass2,
                    coeff1=args.coeff1,
                    coeff2=args.coeff2,
                )
            )
        elif args.cmd == "ph":
            _print_json(compute_ph(args.kind, args.molarity, valence=args.valence, ka=args.ka, kb=args.kb))
        elif args.cmd == "quadratic":
            _print_json(compute_quadratic(args.a, args.b, args.c))
    except Exception as exc:
        _print_json({"ok": False, "error": str(exc)})
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
