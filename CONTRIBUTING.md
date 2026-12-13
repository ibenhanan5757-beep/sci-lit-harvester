# Contributing to `sci-lit-harvester`

Contributions that improve database connector reliability, retraction metadata coverage, PDF extraction accuracy, or offline verification tests are welcome.

## Development Setup

```bash
git clone https://github.com/ibenhanan5757-beep/sci-lit-harvester.git
cd sci-lit-harvester
pip install --no-deps -e .
python -m unittest discover -s tests -v
```

## Pull Request Checklist

1. Keep core acquisition, bibliometrics, and exact calculation modules zero-dependency (Python 3.10+ stdlib only); keep PDF parser packages optional.
2. Add mocked HTTP unit tests in `tests/` so CI runs 100% offline.
3. Preserve `_manifest.json` (`sci-agent-guard/manifest-1.0`) schema compatibility with `sci-agent-guard`.
4. Ensure `python examples/demo_manifest_pipeline.py` and `python examples/demo_exact_chemistry.py` exit with status `0`.
