"""Offline demonstration of AST-safe math evaluation and exact Fraction stoichiometry/pH verification."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from sci_lit_harvester.exact_verify import (  # noqa: E402
    compute_ph,
    compute_quadratic,
    compute_stoichiometry,
    safe_eval_math,
)


def main() -> None:
    expr = safe_eval_math("comb(10, 3) * sqrt(144) / 6")
    stoich = compute_stoichiometry(
        mass_g=4.0,
        molar_mass=40.0,
        volume_l=0.5,
        mass2_g=3.65,
        molar_mass2=36.5,
        coeff1=1,
        coeff2=1,
    )
    weak_acid = compute_ph("weak-acid", molarity=0.1, ka=1.8e-5)
    quad = compute_quadratic(1.0, -5.0, 6.0)

    report = {
        "safe_eval": expr,
        "stoichiometry": stoich,
        "acetic_acid_ph": weak_acid,
        "quadratic": quad,
    }
    print(json.dumps(report, indent=2))
    assert expr["value"] == 240.0
    assert stoich["limiting_reagent"] == "stoichiometric_balance"
    assert abs(weak_acid["ph"] - 2.8753) < 0.001


if __name__ == "__main__":
    main()
