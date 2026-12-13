---
title: 'sci-lit-harvester: Zero-Dependency Multi-Database Literature Acquisition, SHA-256 Provenance, and Deterministic Exact Verification'
tags:
  - Python
  - scientific literature
  - bibliometrics
  - provenance
  - reproducibility
  - stoichiometry
authors:
  - name: Benhanan El-Barqie
    orcid: 0009-0006-9744-4223
    affiliation: 1
affiliations:
  - name: MAN Insan Cendekia Pekalongan, Indonesia
    index: 1
date: 14 December 2026
bibliography: paper.bib
---

# Summary

Research agents query external literature APIs on every synthesis pass. Ad-hoc glue scripts often lose source URLs, skip retraction checks, or overwrite cached text before audits can run. Downstream checkers cannot detect a silent substitution once the raw file disappears from disk. `sci-lit-harvester` closes that acquisition gap using only Python's standard library. It queries OpenAlex, arXiv, PubMed, Europe PMC [@europepmc2015nar], Crossref [@hendricks2020crossref], Semantic Scholar, DOAJ, openFDA, and ClinicalTrials.gov through one uniform record type. Every downloaded XML or abstract entry is hashed with SHA-256 and logged inside `_manifest.json`. That ledger matches the `sci-agent-guard/manifest-1.0` schema expected by downstream provenance checks.

# Statement of Need

Scholarly metadata APIs such as Crossref [@hendricks2020crossref], Europe PMC [@europepmc2015nar], and open citation graphs [@peroni2020opencitations] expose machine-readable identifiers and update notices. Even with rich registries, recent benchmarks show that language models still fabricate citations and alter numeric findings when workflows rely on parametric memory [@khajavi2026citecheck; @neralla2026hallucination]. Existing Python clients usually target a single API or pull in heavy transitive stacks. Few preserve cryptographic custody from API fetch to claim audit. Early-career researchers also run numerical checks on reaction yields and buffer pH, yet naive scripts often expose unsafe `eval()` hooks. Keeping acquisition, custody logging, and arithmetic inside one standard-library package eliminates dependency conflicts across headless CI runners. It runs identically on laptops and CI workers.

# Architecture

The package implements Stage 1 (Acquisition) alongside `sci-agent-guard` and `rea-visual-verify`: `connectors` throttles requests and stops OpenAlex calls when `x-ratelimit-remaining: 0`, serving cached SHA-256 files instead, while `bibliometrics` runs `gap_radar` and `citation_snowball`. Custody lives inside `acquisition`, screening DOIs for retractions before atomic `_manifest.json` writes and `quote_search`, while optional `pdf_extract` readers and AST-whitelisted `exact_verify` stoichiometry and quadratic pH solvers round out the CLI.

# References
