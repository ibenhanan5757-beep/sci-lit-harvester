"""Subprocess end-to-end CLI tests for `sci-lit`."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{SRC}{os.pathsep}{existing}" if existing else str(SRC)
    return subprocess.run(
        [sys.executable, "-m", "sci_lit_harvester.cli", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )


class TestCli(unittest.TestCase):
    def test_cli_help_and_exact_commands(self) -> None:
        h = _run_cli("--help")
        self.assertEqual(h.returncode, 0)
        self.assertIn("verify-manifest", h.stdout)

        ev = _run_cli("exact-eval", "comb(8, 2) * 3")
        self.assertEqual(ev.returncode, 0)
        self.assertEqual(json.loads(ev.stdout)["value"], 84)

        sto = _run_cli("stoich", "--mass", "4.0", "--molar-mass", "40.0", "--volume-l", "0.5")
        self.assertEqual(sto.returncode, 0)
        self.assertAlmostEqual(json.loads(sto.stdout)["reactant_1"]["molarity"], 0.2, places=6)

        ph_res = _run_cli("ph", "--kind", "weak-acid", "--molarity", "0.1", "--ka", "1.8e-5")
        self.assertEqual(ph_res.returncode, 0)
        self.assertAlmostEqual(json.loads(ph_res.stdout)["ph"], 2.8753, places=3)

    def test_cli_verify_manifest_and_quote_search(self) -> None:
        from sci_lit_harvester.acquisition import record_download

        with tempfile.TemporaryDirectory() as tmp:
            src_dir = Path(tmp)
            p = src_dir / "source1.md"
            p.write_text(
                "<!-- page: 3 -->\n"
                "Observed accuracy is 93.6% across 47 teams in the completed coastal geomatics evaluation study.",
                encoding="utf-8",
            )
            record_download(src_dir, p, source_url="https://example.org/s1", doi="10.1000/s1")

            man = _run_cli("verify-manifest", str(src_dir))
            self.assertEqual(man.returncode, 0)
            self.assertTrue(json.loads(man.stdout)["ok"])

            tiny = src_dir / "tiny.md"
            tiny.write_text("short", encoding="utf-8")
            record_download(src_dir, tiny, source_url="https://example.org/tiny", doi="10.1000/t")
            bad = _run_cli("verify-manifest", str(src_dir))
            self.assertEqual(bad.returncode, 1)

            q = _run_cli("quote-search", str(src_dir), "93.6% across 47 teams")
            self.assertEqual(q.returncode, 0)
            hits = json.loads(q.stdout)
            self.assertEqual(hits[0]["page"], 3)


if __name__ == "__main__":
    unittest.main()
