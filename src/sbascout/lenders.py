"""Find the lenders that make loans like the one a business needs, where it needs it.

Comparable loans are recent approvals in the same program, place, industry and size
range. When too few exist, the search widens one step at a time (narrower industry
code to broader, county to state, size range to any) and says which step it used.
"""

from __future__ import annotations

import sqlite3
import statistics
from typing import Dict, List, Optional, Tuple

from .risk import SECTORS, sector

AMOUNT_BAND = (0.5, 2.0)


def _industry_clause(code: str) -> Tuple[str, List[str]]:
    if len(code) == 2:
        codes = [c for c in ("31", "32", "33", "44", "45", "48", "49") if sector(c) == sector(code)] or [code]
        return "substr(naics, 1, 2) IN (" + ",".join("?" * len(codes)) + ")", codes
    return f"substr(naics, 1, {len(code)}) = ?", [code]


def ladder(county: Optional[str], naics: Optional[str], amount: Optional[float]) -> List[Dict[str, object]]:
    """The search steps, narrowest first."""
    codes: List[Optional[str]] = []
    if naics:
        n = naics.strip()
        codes = [n] + [n[:k] for k in (4, 3, 2) if k < len(n)]
    steps = []

    def add(geo, code, band):
        steps.append({"county": geo, "naics": code, "band": band})

    band = AMOUNT_BAND if amount else None
    if county:
        for c in codes or [None]:
            add(county, c, band)
    for c in codes or [None]:
        add(None, c, band)
    if codes and band:
        add(None, codes[-1], None)
    if codes:
        add(None, None, band)
    if band:
        add(None, None, None)
    seen, out = set(), []
    for s in steps:
        key = (s["county"], s["naics"], s["band"])
        if key not in seen:
            seen.add(key)
            out.append(s)
    return out


def describe(step: Dict[str, object], state: str, amount: Optional[float]) -> str:
    parts = [f"{step['county'].title()} County, {state}" if step["county"] else f"anywhere in {state}"]
    code = step["naics"]
    if code:
        label = SECTORS.get(sector(code), "") if len(code) == 2 else ""
        parts.append(f"NAICS {code}" + (f" ({label})" if label else ""))
    else:
        parts.append("any industry")
    if step["band"] and amount:
        lo, hi = step["band"]
        parts.append(f"${amount * lo:,.0f} to ${amount * hi:,.0f}")
    else:
        parts.append("any loan size")
    return ", ".join(parts)


def find(
    con: sqlite3.Connection,
    state: str,
    county: Optional[str] = None,
    naics: Optional[str] = None,
    amount: Optional[float] = None,
    program: str = "7a",
    years: int = 3,
    min_comparables: int = 15,
    top: int = 15,
) -> Dict[str, object]:
    state = state.upper()
    county = county.upper().replace(" COUNTY", "") if county else None
    last_fy = con.execute("SELECT max(approval_fy) FROM loans WHERE program = ?", (program,)).fetchone()[0]
    first_fy = last_fy - years + 1
    base = "program = ? AND project_state = ? AND approval_fy >= ? AND status != 'cancelled'"
    base_args: List[object] = [program, state, first_fy]
    chosen, rows = None, []
    for step in ladder(county, naics, amount):
        sql, args = base, list(base_args)
        if step["county"]:
            sql += " AND project_county = ?"
            args.append(step["county"])
        if step["naics"]:
            clause, codes = _industry_clause(step["naics"])
            sql += " AND " + clause
            args += codes
        if step["band"] and amount:
            sql += " AND amount BETWEEN ? AND ?"
            args += [amount * step["band"][0], amount * step["band"][1]]
        rows = con.execute(
            "SELECT lender_key, lender_name, lender_city, lender_state, amount, rate, term_months, express, delegated "
            f"FROM loans WHERE {sql}",
            args,
        ).fetchall()
        chosen = step
        if len(rows) >= min_comparables:
            break
    statewide = dict(
        con.execute(
            f"SELECT lender_key, count(*) FROM loans WHERE {base} GROUP BY lender_key",
            base_args,
        ).fetchall()
    )
    perf = {}
    if con.execute("SELECT name FROM sqlite_master WHERE name = 'lender_performance'").fetchone():
        perf = {r["lender_key"]: dict(r) for r in con.execute("SELECT * FROM lender_performance")}
    groups: Dict[str, List[sqlite3.Row]] = {}
    for r in rows:
        groups.setdefault(r["lender_key"], []).append(r)
    lenders = []
    for key, rs in groups.items():
        rates = [r["rate"] for r in rs if r["rate"]]
        terms = [r["term_months"] for r in rs if r["term_months"]]
        names = statistics.mode([r["lender_name"] for r in rs])
        first = next(r for r in rs if r["lender_name"] == names)
        p = perf.get(key)
        lenders.append({
            "lender_key": key, "lender": names,
            "location": f"{first['lender_city'].title()}, {first['lender_state']}".strip(", "),
            "comparable_loans": len(rs), "share": round(len(rs) / len(rows), 3),
            "median_amount": statistics.median(r["amount"] for r in rs if r["amount"] is not None),
            "median_rate": round(statistics.median(rates), 2) if rates else None,
            "median_term_years": round(statistics.median(terms) / 12, 1) if terms else None,
            "express_share": round(sum(r["express"] for r in rs) / len(rs), 2),
            "delegated_share": round(sum(r["delegated"] for r in rs) / len(rs), 2),
            "statewide_loans": statewide.get(key, 0),
            "chargeoff_ratio": p["ratio"] if p else None, "chargeoff_flag": p["outside"] if p else None,
        })  # fmt: skip
    lenders.sort(key=lambda x: (-x["comparable_loans"], -x["statewide_loans"]))
    return {
        "program": program,
        "fiscal_years": [first_fy, last_fy],
        "criteria": describe(chosen, state, amount) if chosen else "",
        "comparables": len(rows),
        "lenders_found": len(lenders),
        "lenders": lenders[:top],
    }
