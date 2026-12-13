"""Offline unit tests for AST-whitelisted math, exact stoichiometry/pH, and PDF helpers."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from sci_lit_harvester.exact_verify import (
    compute_ph,
    compute_quadratic,
    compute_stoichiometry,
    safe_eval_math,
)
from sci_lit_harvester.pdf_extract import (
    clean_control_chars,
    format_pages_markdown,
    parse_page_range,
)


class TestExactAndPdf(unittest.TestCase):
    def test_safe_eval_math_and_security_rejection(self) -> None:
        self.assertEqual(safe_eval_math("comb(6, 2) + gcd(12, 18)")["value"], 21)
        frac = safe_eval_math("Fraction(1, 3) + Fraction(1, 6)")
        self.assertEqual(frac["fraction"], "1/2")

        for dangerous in [
            "__import__('os').system('echo pwned')",
            "(1).__class__.__mro__",
            "2 ** 50000",
            "round(1.5, ndigits=1)",
            "unknown_var + 1",
        ]:
            with self.assertRaises(ValueError):
                safe_eval_math(dangerous)

    def test_stoichiometry_limiting_reagent(self) -> None:
        res = compute_stoichiometry(mass_g=4.0, molar_mass=40.0, volume_l=0.5, mass2_g=1.825, molar_mass2=36.5, coeff1=1, coeff2=1)
        self.assertEqual(res["reactant_1"]["moles_fraction"], "1/10")
        self.assertAlmostEqual(res["reactant_1"]["molarity"], 0.2, places=6)
        self.assertEqual(res["limiting_reagent"], "reactant_2")
        self.assertAlmostEqual(res["excess_reactant_1_moles"], 0.05, places=6)

    def test_ph_and_quadratic(self) -> None:
        sa = compute_ph("strong-acid", 0.01)
        self.assertEqual(sa["ph"], 2.0)
        wa = compute_ph("weak-acid", 0.1, ka=1.8e-5)
        self.assertAlmostEqual(wa["ph"], 2.8753, places=3)
        wb = compute_ph("weak-base", 0.1, kb=1.8e-5)
        self.assertGreater(wb["ph"], 11.0)

        q_real = compute_quadratic(1.0, -5.0, 6.0)
        self.assertEqual(q_real["root_type"], "real_distinct")
        self.assertEqual(q_real["roots"], [2.0, 3.0])

        q_comp = compute_quadratic(1.0, 0.0, 4.0)
        self.assertEqual(q_comp["root_type"], "complex")

    def test_pdf_helpers(self) -> None:
        self.assertEqual(parse_page_range(None, 8), (1, 8))
        self.assertEqual(parse_page_range("3", 8), (3, 3))
        self.assertEqual(parse_page_range("2-15", 8), (2, 8))
        with self.assertRaises(ValueError):
            parse_page_range("6-2", 8)

        cleaned = clean_control_chars("Alpha\x00\x07Beta\nGamma\tDelta")
        self.assertEqual(cleaned, "AlphaBeta\nGamma\tDelta")

        md = format_pages_markdown({"pages": [{"page": 2, "text": "Content page 2."}]})
        self.assertIn("<!-- page: 2 -->", md)


if __name__ == "__main__":
    unittest.main()
