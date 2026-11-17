"""How SBA loans performed: charge-off within a fixed window, by segment and by lender.

The measure is the share of disbursed loans that SBA charged off within WINDOW_YEARS
of approval. SBA charges a loan off only after the lender has liquidated it, a median
of nearly five years after approval for 7(a) loans, so a short window measures how
fast lenders liquidate as much as how often loans fail: five years after approval
catches about half of the charge-offs that eventually happen, ten years catches over
90%. Only loans approved in fiscal years observed for the whole window are used.
Loans paid off early stay in the denominator: they did not charge off.

Lenders are compared by indirect standardization. A main-effects model (program,
industry, loan size, approval year, Express, business age, state), fitted to every
loan by iterative proportional fitting, gives each loan an expected chance of
charge-off; a lender's expected count is the sum over its loans, and observed over
expected says whether it did better or worse than its mix of loans predicts. The
funnel that separates real differences from noise allows for between-lender
variation (Spiegelhalter 2005), so only lenders well outside it are flagged.
"""

from __future__ import annotations

import math
import sqlite3
from collections import defaultdict
from datetime import date
from typing import Dict, Iterable, List, Optional, Tuple

WINDOW_YEARS = 10
FIRST_FY = 2010
Z95 = 1.959964

SECTORS = {
    "11": "Agriculture, forestry, fishing",
    "21": "Mining, oil and gas",
    "22": "Utilities",
    "23": "Construction",
    "31": "Manufacturing",
    "42": "Wholesale trade",
    "44": "Retail trade",
    "48": "Transportation and warehousing",
    "51": "Information",
    "52": "Finance and insurance",
    "53": "Real estate and rental",
    "54": "Professional and technical services",
    "55": "Management of companies",
    "56": "Administrative and support services",
    "61": "Educational services",
    "62": "Health care and social assistance",
    "71": "Arts, entertainment, recreation",
    "72": "Accommodation and food services",
    "81": "Other services",
    "92": "Public administration",
}
_SECTOR_OF = {"32": "31", "33": "31", "45": "44", "49": "48"}

SIZE_BANDS = [(0, 150_000, "Up to $150k"), (150_000, 350_000, "$150k–$350k"), (350_000, 1_000_000, "$350k–$1M"),
              (1_000_000, 2_000_000, "$1M–$2M"), (2_000_000, float("inf"), "Over $2M")]  # fmt: skip

AGE_LABELS = {
    "startup": "Startup (loan opens the business)",
    "new": "New business (2 years or less)",
    "existing": "Existing business",
    "ownership_change": "Change of ownership",
    "unknown": "Not reported",
}


def sector(naics: Optional[str]) -> str:
    two = (naics or "")[:2]
    return _SECTOR_OF.get(two, two) if two else "??"


def size_band(amount: Optional[float]) -> str:
    a = amount or 0.0
    for lo, hi, label in SIZE_BANDS:
        if lo <= a < hi:
            return label
    return SIZE_BANDS[-1][2]


def wilson(k: int, n: int, z: float = Z95) -> Tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def byar(observed: int, expected: float, z: float = Z95) -> Tuple[float, float]:
    """Byar's approximation to the exact Poisson interval for observed/expected."""
    if expected <= 0:
        return (0.0, float("inf"))
    o = observed
    lo = 0.0 if o == 0 else o * (1 - 1 / (9 * o) - z / (3 * math.sqrt(o))) ** 3 / expected
    o1 = o + 1
    hi = o1 * (1 - 1 / (9 * o1) + z / (3 * math.sqrt(o1))) ** 3 / expected
    return (lo, hi)


def poisson_quantile(mean: float, p: float) -> int:
    """Smallest k with P(X <= k) >= p for X ~ Poisson(mean)."""
    if mean <= 0:
        return 0
    k, term = 0, math.exp(-mean) if mean < 700 else 0.0
    if term == 0.0:  # large means: normal approximation with continuity correction is exact enough
        return max(0, int(math.floor(mean + _norm_ppf(p) * math.sqrt(mean) + 0.5)))
    total = term
    while total < p:
        k += 1
        term *= mean / k
        total += term
    return k


def _norm_ppf(p: float) -> float:
    # Acklam's rational approximation; plenty for control limits
    a = [
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    ]
    b = [-5.447609879822406e01, 1.615858368580409e02, -1.556989798598866e02, 6.680131188771972e01, -1.328068155288572e01]
    c = [
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    ]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00, 3.754408661907416e00]
    if p < 0.02425:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1
        )
    if p > 1 - 0.02425:
        return -_norm_ppf(1 - p)
    q = p - 0.5
    r = q * q
    return (
        (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5])
        * q
        / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)
    )


def funnel_limits(expected: float, p: float) -> Tuple[float, float]:
    """Two-sided limits for observed/expected when the lender is no different from its mix predicts."""
    lo = poisson_quantile(expected, (1 - p) / 2)
    hi = poisson_quantile(expected, 1 - (1 - p) / 2)
    return (lo / expected, hi / expected) if expected > 0 else (0.0, float("inf"))


def _years_after(d: str, years: int) -> date:
    y, m, dd = (int(x) for x in d[:10].split("-"))
    try:
        return date(y + years, m, dd)
    except ValueError:  # 29 February in a year that has none
        return date(y + years, m, 28)


def cohort_years(as_of: str, window: int = WINDOW_YEARS, first: int = FIRST_FY) -> Tuple[int, int]:
    """Fiscal years whose every loan has been observed for the whole window (FY ends 30 September)."""
    d = date.fromisoformat(as_of[:10])
    last = d.year - window if (d.month, d.day) >= (9, 30) else d.year - window - 1
    return (first, last)


def cohort_loans(
    con: sqlite3.Connection, program: Optional[str] = None, cohort: Optional[Tuple[int, int]] = None, window: int = WINDOW_YEARS
) -> List[Dict[str, object]]:
    """Disbursed loans approved in the cohort, each marked with whether it charged off within the window."""
    if cohort is None:
        cohort = cohort_years(con.execute("SELECT value FROM meta WHERE key = 'as_of'").fetchone()[0], window)
    sql = (
        "SELECT program, lender_key, lender_name, approval_date, approval_fy, amount, naics, express, age_group, "
        "franchise_name, status, chargeoff_date, project_state FROM loans "
        "WHERE status IN ('paid', 'charged_off', 'active') AND approval_fy BETWEEN ? AND ?"
    )
    args: List[object] = [cohort[0], cohort[1]]
    if program:
        sql += " AND program = ?"
        args.append(program)
    out = []
    for r in con.execute(sql, args):
        if r["status"] == "charged_off" and not r["chargeoff_date"]:
            continue  # charged off on an unknown date: cannot tell whether inside the window
        end = _years_after(r["approval_date"], window).isoformat()
        out.append({
            "program": r["program"], "lender_key": r["lender_key"], "lender_name": r["lender_name"],
            "fy": r["approval_fy"], "amount": r["amount"], "sector": sector(r["naics"]), "express": r["express"],
            "age": r["age_group"], "franchise": r["franchise_name"], "state": r["project_state"],
            "event": bool(r["chargeoff_date"] and r["chargeoff_date"] <= end),
        })  # fmt: skip
    return out


def rate_table(loans: Iterable[Dict[str, object]], key) -> List[Dict[str, object]]:
    n: Dict[object, int] = defaultdict(int)
    k: Dict[object, int] = defaultdict(int)
    for x in loans:
        g = key(x)
        if g is None:
            continue
        n[g] += 1
        k[g] += x["event"]
    rows = []
    for g in n:
        lo, hi = wilson(k[g], n[g])
        rows.append({"group": g, "loans": n[g], "charged_off": k[g], "rate": k[g] / n[g], "ci": (lo, hi)})
    return rows


FACTORS = ("program", "sector", "size", "fy", "express", "age", "state")
RECEIVER = "federal deposit insurance corporation"  # holds loans of failed banks; not a lender to compare


MIN_LEVEL = 300  # factor levels with fewer loans are pooled into "other"


def _raw_levels(x: Dict[str, object]) -> Tuple:
    return (x["program"], x["sector"], size_band(x["amount"]), x["fy"], x["express"], x["age"], x["state"])


def _levels(x: Dict[str, object], rare: Tuple[frozenset, ...]) -> Tuple:
    return tuple("other" if lv in rare[f] else lv for f, lv in enumerate(_raw_levels(x)))


def fit_main_effects(loans: List[Dict[str, object]], iterations: int = 60, tol: float = 1e-7) -> Dict[str, object]:
    """Multiplicative main-effects model for the charge-off rate, fitted by iterative proportional fitting.

    rate(loan) = base * product over factors of multiplier[factor][level]. At convergence the
    model reproduces the observed charge-offs within every level of every factor.
    """
    counts = [defaultdict(int) for _ in FACTORS]
    for x in loans:
        for f, lv in enumerate(_raw_levels(x)):
            counts[f][lv] += 1
    rare = tuple(frozenset(lv for lv, c in counts[f].items() if c < MIN_LEVEL) for f in range(len(FACTORS)))
    n_p: Dict[Tuple, int] = defaultdict(int)
    k_p: Dict[Tuple, int] = defaultdict(int)
    for x in loans:
        p = _levels(x, rare)
        n_p[p] += 1
        k_p[p] += x["event"]
    patterns = list(n_p)
    n = [n_p[p] for p in patterns]
    k = [k_p[p] for p in patterns]
    base = sum(k) / max(1, sum(n))
    mult = [defaultdict(lambda: 1.0) for _ in FACTORS]
    pred = [base] * len(patterns)
    for _ in range(iterations):
        worst = 0.0
        for f in range(len(FACTORS)):
            obs: Dict[object, float] = defaultdict(float)
            exp: Dict[object, float] = defaultdict(float)
            for i, p in enumerate(patterns):
                obs[p[f]] += k[i]
                exp[p[f]] += n[i] * pred[i]
            change = {lv: (obs[lv] / exp[lv] if exp[lv] > 0 else 1.0) for lv in exp}
            for lv, c in change.items():
                mult[f][lv] *= c
                worst = max(worst, abs(c - 1.0))
            for i, p in enumerate(patterns):
                pred[i] *= change[p[f]]
        if worst < tol:
            break
    # report multipliers relative to the most common level of each factor
    rel = {}
    for f, name in enumerate(FACTORS):
        size_of: Dict[object, int] = defaultdict(int)
        for i, p in enumerate(patterns):
            size_of[p[f]] += n[i]
        ref = max(size_of, key=size_of.get)
        rel[name] = {"reference": ref, "levels": {lv: (mult[f][lv] / mult[f][ref], size_of[lv]) for lv in size_of}}
    return {"rare": rare, "multipliers": rel, "_mult": mult, "base": base}


def expected_rate(model: Dict[str, object], x: Dict[str, object]) -> float:
    p = _levels(x, model["rare"])
    r = model["base"]
    for f, lv in enumerate(p):
        r *= model["_mult"][f][lv]
    return min(r, 0.99)


def overdispersion(ratios: List[Tuple[float, float]], winsor: float = 0.1) -> Tuple[float, float]:
    """(phi, tau2) for O/E ratios with expected counts, by Spiegelhalter's additive random-effects method.

    Lenders differ for reasons no stratum captures (local economies, collateral practice),
    so pure Poisson limits flag almost every large lender. tau2 is the between-lender
    variance of the ratio left after the Poisson noise; the funnel widens by it.
    """
    pts = [(o / e, e) for o, e in ratios if e > 0]
    n = len(pts)
    if n < 10:
        return 1.0, 0.0
    z = sorted((y - 1.0) * math.sqrt(e) for y, e in pts)
    lo, hi = z[int(winsor * n)], z[int((1 - winsor) * n) - 1]
    phi = sum(min(max(v, lo), hi) ** 2 for v in z) / n
    w = [e for _, e in pts]  # 1 / var(O/E) under Poisson
    sw, sw2 = sum(w), sum(x * x for x in w)
    tau2 = max(0.0, (n * phi - (n - 1)) / (sw - sw2 / sw))
    return phi, tau2


def funnel(expected: float, tau2: float, z: float) -> Tuple[float, float]:
    half = z * math.sqrt(1.0 / expected + tau2)
    return (max(0.0, 1.0 - half), 1.0 + half)


Z998 = 3.090232


def lender_ratios(loans: List[Dict[str, object]], min_loans: int = 100) -> Tuple[List[Dict[str, object]], Dict[str, float]]:
    """Observed and expected charge-offs per lender, Byar intervals, and position against the funnel.

    Returns (rows, {"phi", "tau2"}). A lender is flagged only outside the 99.8% limits after
    allowing for between-lender variation.
    """
    model = fit_main_effects(loans)
    per: Dict[str, Dict[str, object]] = {}
    names: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for x in loans:
        p = per.setdefault(x["lender_key"], {"loans": 0, "observed": 0, "expected": 0.0, "program": defaultdict(int)})
        p["loans"] += 1
        p["observed"] += x["event"]
        p["expected"] += expected_rate(model, x)
        p["program"][x["program"]] += 1
        names[x["lender_key"]][x["lender_name"]] += 1
    keep = {
        k: p
        for k, p in per.items()
        if p["loans"] >= min_loans and p["expected"] > 0 and RECEIVER not in max(names[k], key=names[k].get).lower()
    }
    phi, tau2 = overdispersion([(p["observed"], p["expected"]) for p in keep.values()])
    out = []
    for key, p in keep.items():
        o, e = p["observed"], p["expected"]
        ratio = o / e
        lo, hi = byar(o, e)
        f95, f998 = funnel(e, tau2, Z95), funnel(e, tau2, Z998)
        out.append({
            "lender_key": key, "lender": max(names[key].items(), key=lambda kv: kv[1])[0],
            "program": max(p["program"].items(), key=lambda kv: kv[1])[0], "loans": p["loans"],
            "observed": o, "expected": round(e, 1), "ratio": round(ratio, 3), "ci": (round(lo, 3), round(hi, 3)),
            "z": round((ratio - 1) / math.sqrt(1 / e + tau2), 2),
            "funnel95": (round(f95[0], 3), round(f95[1], 3)), "funnel998": (round(f998[0], 3), round(f998[1], 3)),
            "outside": "higher" if ratio > f998[1] else "lower" if ratio < f998[0] else "",
        })  # fmt: skip
    out.sort(key=lambda r: -r["expected"])
    return out, {"phi": round(phi, 2), "tau2": round(tau2, 4), "model": model}
