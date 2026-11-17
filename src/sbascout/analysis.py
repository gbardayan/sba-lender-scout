"""Compute the performance tables once, after a build, and keep them in the database."""

from __future__ import annotations

import json
import sqlite3
from typing import Dict, List, Optional

from .risk import (
    AGE_LABELS,
    SECTORS,
    WINDOW_YEARS,
    cohort_loans,
    cohort_years,
    lender_ratios,
    rate_table,
    size_band,
)

SEGMENTS = {
    "fy": ("Approval year", lambda x: x["fy"]),
    "sector": ("Industry", lambda x: x["sector"]),
    "size": ("Loan size", lambda x: size_band(x["amount"])),
    "age": ("Business age", lambda x: x["age"]),
    "express": ("SBA Express", lambda x: "Express" if x["express"] else "Standard"),
    "state": ("State", lambda x: x["state"]),
}
LABELS = {"sector": SECTORS, "age": AGE_LABELS}
SIZE_ORDER = ["Up to $150k", "$150k–$350k", "$350k–$1M", "$1M–$2M", "Over $2M"]


def _rows(table: List[Dict[str, object]], dim: str) -> List[Dict[str, object]]:
    out = []
    for r in table:
        g = r["group"]
        if dim == "sector" and g not in SECTORS:
            continue
        out.append({
            "group": g, "label": LABELS.get(dim, {}).get(g, str(g)), "loans": r["loans"], "charged_off": r["charged_off"],
            "rate": round(100 * r["rate"], 2), "ci": [round(100 * r["ci"][0], 2), round(100 * r["ci"][1], 2)],
        })  # fmt: skip
    if dim == "fy":
        out.sort(key=lambda r: r["group"])
    elif dim == "size":
        out.sort(key=lambda r: SIZE_ORDER.index(r["group"]))
    else:
        out.sort(key=lambda r: -r["loans"])
    return out


def compute(con: sqlite3.Connection) -> Dict[str, object]:
    as_of = con.execute("SELECT value FROM meta WHERE key = 'as_of'").fetchone()[0]
    first, last = cohort_years(as_of)
    loans = cohort_loans(con, cohort=(first, last))
    by_program = {}
    for prog in ("7a", "504"):
        sub = [x for x in loans if x["program"] == prog]
        if not sub:
            continue
        overall = rate_table(sub, lambda x: True)[0]
        by_program[prog] = {
            "loans": overall["loans"],
            "charged_off": overall["charged_off"],
            "rate": round(100 * overall["rate"], 2),
            "ci": [round(100 * overall["ci"][0], 2), round(100 * overall["ci"][1], 2)],
            "segments": {dim: _rows(rate_table(sub, fn), dim) for dim, (_label, fn) in SEGMENTS.items()},
        }
    lenders, od = lender_ratios(loans)
    model = od.pop("model")
    multipliers = {}
    for name, m in model["multipliers"].items():
        if name in ("fy", "state"):
            continue
        labels = LABELS.get({"size": "", "age": "age", "sector": "sector"}.get(name, ""), {})
        multipliers[name] = {
            "reference": labels.get(m["reference"], str(m["reference"])),
            "levels": sorted(
                [
                    {"level": labels.get(lv, str(lv)), "multiplier": round(v, 2), "loans": n}
                    for lv, (v, n) in m["levels"].items()
                    if lv != "other" and n >= 1000
                ],
                key=lambda r: -r["multiplier"],
            ),
        }
    return {
        "as_of": as_of,
        "window_years": WINDOW_YEARS,
        "cohort": [first, last],
        "programs": by_program,
        "lenders": lenders,
        "overdispersion": od,
        "multipliers": multipliers,
    }


def store(con: sqlite3.Connection, result: Optional[Dict[str, object]] = None) -> Dict[str, object]:
    result = result or compute(con)
    con.execute("DROP TABLE IF EXISTS lender_performance")
    con.execute(
        "CREATE TABLE lender_performance (lender_key TEXT PRIMARY KEY, lender TEXT, program TEXT, loans INTEGER, "
        "observed INTEGER, "
        "expected REAL, ratio REAL, ci_low REAL, ci_high REAL, z REAL, outside TEXT)"
    )
    con.executemany(
        "INSERT INTO lender_performance VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                r["lender_key"],
                r["lender"],
                r["program"],
                r["loans"],
                r["observed"],
                r["expected"],
                r["ratio"],
                r["ci"][0],
                r["ci"][1],
                r["z"],
                r["outside"],
            )
            for r in result["lenders"]
        ],
    )
    con.execute("INSERT OR REPLACE INTO meta VALUES ('analysis', ?)", (json.dumps(result),))
    con.commit()
    return result


def load(con: sqlite3.Connection) -> Dict[str, object]:
    row = con.execute("SELECT value FROM meta WHERE key = 'analysis'").fetchone()
    return json.loads(row[0]) if row else store(con)
