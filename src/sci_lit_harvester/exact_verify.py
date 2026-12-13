"""AST-whitelisted mathematical evaluator and exact rational stoichiometry/acid-base verifier."""
from __future__ import annotations

import ast
import math
import operator
from fractions import Fraction
from typing import Any

SAFE_FUNCS = {
    "sqrt": math.sqrt,
    "abs": abs,
    "round": round,
    "pow": pow,
    "log": math.log,
    "log10": math.log10,
    "ln": math.log,
    "exp": math.exp,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "radians": math.radians,
    "degrees": math.degrees,
    "factorial": math.factorial,
    "comb": math.comb,
    "perm": math.perm,
    "gcd": math.gcd,
    "lcm": math.lcm,
    "Fraction": Fraction,
}
SAFE_CONSTS = {"pi": math.pi, "e": math.e}
BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def safe_eval_math(expression: str) -> dict[str, Any]:
    """Evaluate mathematical expressions via a strict AST whitelist (zero eval/exec)."""
    tree = ast.parse(expression.strip(), mode="eval")

    def _eval(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)):
                return node.value
            raise ValueError(f"Unsupported literal type: {type(node.value).__name__}")
        if isinstance(node, ast.Name):
            if node.id in SAFE_CONSTS:
                return SAFE_CONSTS[node.id]
            raise ValueError(f"Disallowed symbol: {node.id}")
        if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPS:
            return UNARY_OPS[type(node.op)](_eval(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in BIN_OPS:
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Pow) and isinstance(right, (int, float)) and abs(right) > 1000:
                raise ValueError("Exponent exceeds safety limit (|exp| > 1000)")
            return BIN_OPS[type(node.op)](left, right)
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in SAFE_FUNCS:
                fname = getattr(node.func, "id", type(node.func).__name__)
                raise ValueError(f"Disallowed function: {fname}")
            if node.keywords:
                raise ValueError("Keyword arguments are not allowed in exact expressions")
            args = [_eval(arg) for arg in node.args]
            return SAFE_FUNCS[node.func.id](*args)
        raise ValueError(f"Disallowed AST node: {type(node).__name__}")

    val = _eval(tree)
    out: dict[str, Any] = {
        "ok": True,
        "expression": expression,
        "value": float(val) if isinstance(val, Fraction) else val,
    }
    if isinstance(val, Fraction):
        out["fraction"] = f"{val.numerator}/{val.denominator}"
    return out


def compute_stoichiometry(
    mass_g: float,
    molar_mass: float,
    *,
    volume_l: float | None = None,
    mass2_g: float | None = None,
    molar_mass2: float | None = None,
    coeff1: int = 1,
    coeff2: int = 1,
) -> dict[str, Any]:
    """Compute exact rational moles, molarity, and optional limiting reagent via Fraction."""
    if molar_mass <= 0 or mass_g < 0:
        raise ValueError("molar_mass must be > 0 and mass_g must be >= 0")
    n1 = Fraction(str(mass_g)) / Fraction(str(molar_mass))
    res: dict[str, Any] = {
        "ok": True,
        "reactant_1": {"moles": float(n1), "moles_fraction": f"{n1.numerator}/{n1.denominator}"},
    }
    if volume_l is not None:
        if volume_l <= 0:
            raise ValueError("volume_l must be > 0")
        molarity = n1 / Fraction(str(volume_l))
        res["reactant_1"]["molarity"] = float(molarity)

    if mass2_g is not None and molar_mass2 is not None:
        if molar_mass2 <= 0 or mass2_g < 0 or coeff1 <= 0 or coeff2 <= 0:
            raise ValueError("molar_mass2 > 0, mass2_g >= 0, and stoichiometric coefficients > 0 required")
        n2 = Fraction(str(mass2_g)) / Fraction(str(molar_mass2))
        x1 = n1 / coeff1
        x2 = n2 / coeff2
        reaction_extent = min(x1, x2)
        if x1 == x2:
            limiting = "stoichiometric_balance"
        elif x1 < x2:
            limiting = "reactant_1"
        else:
            limiting = "reactant_2"
        res["reactant_2"] = {"moles": float(n2), "moles_fraction": f"{n2.numerator}/{n2.denominator}"}
        res["limiting_reagent"] = limiting
        res["reaction_extent_moles"] = float(reaction_extent)
        res["excess_reactant_1_moles"] = float(n1 - coeff1 * reaction_extent)
        res["excess_reactant_2_moles"] = float(n2 - coeff2 * reaction_extent)
    return res


def compute_ph(
    kind: str,
    molarity: float,
    *,
    valence: int = 1,
    ka: float | None = None,
    kb: float | None = None,
) -> dict[str, Any]:
    """Compute exact pH/pOH for strong and weak acids/bases (exact quadratic solver for weak species)."""
    if molarity <= 0 or valence <= 0:
        raise ValueError("molarity and valence must be > 0")
    if kind == "strong-acid":
        h = molarity * valence
        ph = -math.log10(h)
        return {"ok": True, "kind": kind, "h_plus": h, "ph": round(ph, 4), "poh": round(14.0 - ph, 4)}
    if kind == "strong-base":
        oh = molarity * valence
        poh = -math.log10(oh)
        return {"ok": True, "kind": kind, "oh_minus": oh, "poh": round(poh, 4), "ph": round(14.0 - poh, 4)}
    if kind == "weak-acid":
        if not ka or ka <= 0:
            raise ValueError("weak-acid requires ka > 0")
        h = (-ka + math.sqrt(ka * ka + 4.0 * ka * molarity)) / 2.0
        ph = -math.log10(h)
        return {
            "ok": True,
            "kind": kind,
            "h_plus": h,
            "ph": round(ph, 4),
            "poh": round(14.0 - ph, 4),
            "dissociation_pct": round(100.0 * h / molarity, 3),
        }
    if kind == "weak-base":
        if not kb or kb <= 0:
            raise ValueError("weak-base requires kb > 0")
        oh = (-kb + math.sqrt(kb * kb + 4.0 * kb * molarity)) / 2.0
        poh = -math.log10(oh)
        return {
            "ok": True,
            "kind": kind,
            "oh_minus": oh,
            "poh": round(poh, 4),
            "ph": round(14.0 - poh, 4),
            "dissociation_pct": round(100.0 * oh / molarity, 3),
        }
    raise ValueError(f"Unsupported species kind: '{kind}'")


def compute_quadratic(a: float, b: float, c: float) -> dict[str, Any]:
    """Compute discriminant, vertex, and real/complex roots for a*x^2 + b*x + c = 0."""
    if a == 0:
        raise ValueError("Quadratic coefficient 'a' cannot be zero")
    disc = b * b - 4.0 * a * c
    vx = -b / (2.0 * a)
    vy = a * vx * vx + b * vx + c
    out: dict[str, Any] = {"ok": True, "discriminant": disc, "vertex": [vx, vy]}
    if disc >= 0:
        sd = math.sqrt(disc)
        roots = sorted([(-b - sd) / (2.0 * a), (-b + sd) / (2.0 * a)])
        out["root_type"] = "real_equal" if disc == 0 else "real_distinct"
        out["roots"] = roots
    else:
        real_part = -b / (2.0 * a)
        imag_part = math.sqrt(-disc) / (2.0 * a)
        out["root_type"] = "complex"
        out["roots"] = [f"{real_part} - {imag_part}i", f"{real_part} + {imag_part}i"]
    return out
