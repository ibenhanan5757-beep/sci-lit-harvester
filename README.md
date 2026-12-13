# `sci-lit-harvester`

[![CI](https://github.com/ibenhanan5757-beep/sci-lit-harvester/actions/workflows/ci.yml/badge.svg)](https://github.com/ibenhanan5757-beep/sci-lit-harvester/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Release v1.0.0](https://img.shields.io/badge/Release-v1.0.0-green.svg)](https://github.com/ibenhanan5757-beep/sci-lit-harvester/releases/tag/v1.0.0)

Zero-dependency multi-database scientific literature acquisition, citation snowballing, retraction screening, atomic SHA-256 `_manifest.json` provenance, page-exact PDF extraction, and deterministic stoichiometry verification.

- **License:** MIT
- **Python:** 3.10+ (zero mandatory third-party runtime dependencies; optional `[pdf]` extra for PDF extraction)
- **Author:** Benhanan El-Barqie ([ORCID `0009-0006-9744-4223`](https://orcid.org/0009-0006-9744-4223), MAN Insan Cendekia Pekalongan)
- **Research Portal & Preprint:** [https://ibenhanan5757-beep.github.io/](https://ibenhanan5757-beep.github.io/)

![Architecture](docs/architecture.svg)

## 4-Stage Closed-Loop Scientific Pipeline

| Stage | Repository | Responsibility |
|---|---|---|
| Stage 1 · Acquisition | **`sci-lit-harvester`** (this repo) | Multi-DB search, gap radar, snowballing, DOI retraction screen, `_manifest.json` ledger, page-exact PDF & exact chemistry/math checks |
| Stage 2 · Provenance & Eval | [`sci-agent-guard`](https://github.com/ibenhanan5757-beep/sci-agent-guard) | Consumes `_manifest.json` 1:1, audits JSONL agent execution transcripts for Compliance Theater, `AB/BA` blinding, `STOP@k`, GoSkills FTS5 router |
| Stage 3 · Visual Parity | [`rea-visual-verify`](https://github.com/ibenhanan5757-beep/rea-visual-verify) | CPU-only SSIM, EdgeIoU, CIELAB $\Delta E_{2000}$, optional INT8 DINOv2, infographic OKLab/OCR parity, Figma/vector mutation gate |
| Stage 4 · Telemetry & Calibration | [`sci-eval-telemetry`](https://github.com/ibenhanan5757-beep/sci-eval-telemetry) | Stage-gate contracts, cohort-stratified human-vs-LLM calibration, mutation invariants, IDE friction scan, FTS5 memory |

## 60-Second Quickstart

```bash
git clone https://github.com/ibenhanan5757-beep/sci-lit-harvester.git
cd sci-lit-harvester
pip install --no-deps -e .
python -m unittest discover -s tests -v
```

Run the offline demonstrations (zero network calls required):

```bash
python examples/demo_manifest_pipeline.py
python examples/demo_exact_chemistry.py
```

## CLI Commands (`sci-lit`)

| Command | Module | Purpose |
|---|---|---|
| `sci-lit search "<query>" --db openalex,arxiv,europepmc` | `connectors` | Deduplicated multi-registry search with optional `--since`, `--oa`, `--country` |
| `sci-lit gap-radar "topic a;topic b" --country ID` | `bibliometrics` | Compare global vs. national OpenAlex publication output |
| `sci-lit snowball <doi_or_wid> --direction cited_by` | `bibliometrics` | Traverse forward citations, references, or related works |
| `sci-lit verify-doi <doi>` | `acquisition` | Verify metadata in Crossref and retraction flags in OpenAlex |
| `sci-lit fetch-oa <doi> --out sources/` | `acquisition` | Download open-access full text XML and log SHA-256 into `_manifest.json` |
| `sci-lit verify-manifest sources/` | `acquisition` | Verify file integrity against `_manifest.json` (`sci-agent-guard/manifest-1.0`) |
| `sci-lit quote-search sources/ "<pattern>"` | `acquisition` | Retrieve verbatim quote snippets and `<!-- page: N -->` anchors on disk |
| `sci-lit extract-pdf paper.pdf --pages 2-4 --markdown` | `pdf_extract` | Page-exact text & URI extraction (`[pdf]` optional extra) |
| `sci-lit exact-eval "<expr>"` | `exact_verify` | AST-whitelisted math evaluator (zero `eval`/`exec`, rational `Fraction` support) |
| `sci-lit stoich --mass 4 --molar-mass 40 ...` | `exact_verify` | Exact rational stoichiometry and limiting-reagent verification |
| `sci-lit ph --kind weak-acid --molarity 0.1 --ka 1.8e-5` | `exact_verify` | Exact quadratic pH/pOH calculator for strong/weak acids & bases |
| `sci-lit quadratic --a 1 --b -5 --c 6` | `exact_verify` | Discriminant, vertex, and real/complex roots |

## Citation

See [`CITATION.cff`](CITATION.cff) or [`paper/paper.md`](paper/paper.md).
