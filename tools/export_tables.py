"""Write the analysis tables in analysis/ from a built database.

python tools/export_tables.py ~/.cache/sba-lender-scout
"""

import csv
import json
import os
import sqlite3
import sys

from sbascout.analysis import load

cache = os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else "~/.cache/sba-lender-scout")
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "analysis")
os.makedirs(out, exist_ok=True)
con = sqlite3.connect(os.path.join(cache, "loans.sqlite"))
con.row_factory = sqlite3.Row
a = load(con)
with open(os.path.join(out, "lender_performance.csv"), "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(
        [
            "lender_key",
            "lender",
            "program",
            "loans",
            "charged_off",
            "expected",
            "ratio",
            "ci_low",
            "ci_high",
            "z",
            "outside_funnel",
        ]
    )
    for r in a["lenders"]:
        w.writerow(
            [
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
            ]
        )
with open(os.path.join(out, "charge_off_rates.csv"), "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["program", "dimension", "group", "loans", "charged_off", "rate_pct", "ci_low_pct", "ci_high_pct"])
    for prog, p in a["programs"].items():
        for dim, rows in p["segments"].items():
            for r in rows:
                w.writerow([prog, dim, r["label"], r["loans"], r["charged_off"], r["rate"], r["ci"][0], r["ci"][1]])
summary = {k: a[k] for k in ("as_of", "window_years", "cohort", "overdispersion", "multipliers")}
summary["programs"] = {p: {k: v for k, v in d.items() if k != "segments"} for p, d in a["programs"].items()}
summary["lenders_compared"] = len(a["lenders"])
summary["outside_funnel"] = {s: sum(1 for r in a["lenders"] if r["outside"] == s) for s in ("higher", "lower")}
with open(os.path.join(out, "summary.json"), "w", encoding="utf-8") as fh:
    json.dump(summary, fh, indent=1, ensure_ascii=False)
print("wrote", out)
