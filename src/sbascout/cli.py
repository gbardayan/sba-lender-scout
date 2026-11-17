"""sba-scout command line."""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import statistics
import sys
from typing import List, Optional

from . import __version__
from .analysis import load, store
from .data import CACHE, DB_NAME, as_of, build, connect, fetch
from .lenders import find
from .risk import SECTORS, rate_table, sector, wilson


def _money(v: Optional[float]) -> str:
    return "" if v is None else f"${v:,.0f}"


_NUMERIC = re.compile(r"^[\s$%.,x!0-9–-]*$")


def _table(headers: List[str], rows: List[List[object]]) -> str:
    cells = [[str(c) for c in r] for r in rows]
    widths = [max(len(h), *(len(r[i]) for r in cells)) if cells else len(h) for i, h in enumerate(headers)]
    right = [bool(cells) and all(_NUMERIC.match(r[i]) for r in cells) for i in range(len(headers))]

    def line(r: List[str]) -> str:
        return "  ".join(c.rjust(w) if right[i] else c.ljust(w) for i, (c, w) in enumerate(zip(r, widths))).rstrip()

    return "\n".join([line(headers), line(["-" * w for w in widths])] + [line(r) for r in cells])


def cmd_fetch(args) -> int:
    paths = fetch(args.cache, since=args.since)
    return _build(paths, args.cache)


def cmd_build(args) -> int:
    return _build(args.files, args.cache)


def _build(paths: List[str], cache: str) -> int:
    os.makedirs(cache, exist_ok=True)
    db = os.path.join(cache, DB_NAME)
    n = build(paths, db)
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    r = store(con)
    print(f"{n:,} loans as of {r['as_of']} in {db}", file=sys.stderr)
    return 0


def cmd_lenders(args) -> int:
    con = connect(args.cache)
    res = find(con, args.state, args.county, args.naics, args.amount, args.program, args.years, args.min, args.top)
    if args.json:
        print(json.dumps(res, indent=1))
        return 0
    fy = res["fiscal_years"]
    print(
        f"{res['comparables']} comparable {res['program']} loans approved FY{fy[0]}–FY{fy[1]} ({res['criteria']}), {res['lenders_found']} lenders\n"
    )
    rows = []
    for x in res["lenders"]:
        perf = (
            ""
            if x["chargeoff_ratio"] is None
            else f"{x['chargeoff_ratio']:.2f}" + (" !" if x["chargeoff_flag"] == "higher" else "")
        )
        rows.append([
            x["lender"][:44], x["location"], x["comparable_loans"], x["statewide_loans"], _money(x["median_amount"]),
            "" if x["median_rate"] is None else f"{x['median_rate']:.2f}%", "" if x["median_term_years"] is None else x["median_term_years"],
            f"{100 * x['express_share']:.0f}%", perf,
        ])  # fmt: skip
    print(
        _table(["Lender", "Based in", "Like yours", "In state", "Median", "Rate", "Years", "Express", "Charge-offs vs mix"], rows)
    )
    print(
        "\nCharge-offs vs mix: observed / expected charge-offs on the lender's older loans (1.00 = what its mix predicts; ! = well above)."
    )
    return 0


def cmd_lender(args) -> int:
    con = connect(args.cache)
    q = args.query.strip()
    keys = [
        r[0]
        for r in con.execute("SELECT DISTINCT lender_key FROM loans WHERE lender_key = ? OR lender_name LIKE ?", (q, f"%{q}%"))
    ]
    if not keys:
        print(f"no lender matches {q!r}", file=sys.stderr)
        return 1
    if len(keys) > 1:
        names = con.execute(
            f"SELECT lender_key, lender_name, count(*) n FROM loans WHERE lender_key IN ({','.join('?' * len(keys))}) GROUP BY lender_key ORDER BY n DESC",
            keys,
        ).fetchall()
        print(f"{len(keys)} lenders match {q!r}; showing the largest. Use the key to pick another:")
        for r in names[:10]:
            print(f"  {r['lender_key']:<24} {r['lender_name']} ({r['n']:,} loans)")
        print()
        keys = [names[0]["lender_key"]]
    key = keys[0]
    rows = con.execute("SELECT * FROM loans WHERE lender_key = ? AND status != 'cancelled'", (key,)).fetchall()
    name = statistics.mode(r["lender_name"] for r in rows)
    first = next(r for r in rows if r["lender_name"] == name)
    print(f"{name}  ({key}, {first['lender_city'].title()}, {first['lender_state']})")
    print(
        f"{len(rows):,} SBA loans approved FY{min(r['approval_fy'] for r in rows)}–FY{max(r['approval_fy'] for r in rows)}, data as of {as_of(con)}\n"
    )
    by_fy = {}
    for r in rows:
        by_fy.setdefault(r["approval_fy"], []).append(r)
    print(_table(["FY", "Loans", "Approved", "Median", "Express"], [
        [fy, len(rs), _money(sum(r["amount"] or 0 for r in rs)), _money(statistics.median(r["amount"] or 0 for r in rs)),
         f"{100 * sum(r['express'] for r in rs) / len(rs):.0f}%"] for fy, rs in sorted(by_fy.items())]))  # fmt: skip
    states, sectors_ = {}, {}
    for r in rows:
        states[r["project_state"]] = states.get(r["project_state"], 0) + 1
        sectors_[sector(r["naics"])] = sectors_.get(sector(r["naics"]), 0) + 1
    print("\nTop states: " + ", ".join(f"{s} {n:,}" for s, n in sorted(states.items(), key=lambda kv: -kv[1])[:8]))
    print(
        "Top industries: "
        + ", ".join(f"{SECTORS.get(s, s)} {n:,}" for s, n in sorted(sectors_.items(), key=lambda kv: -kv[1])[:5])
    )
    p = con.execute("SELECT * FROM lender_performance WHERE lender_key = ?", (key,)).fetchone()
    a = load(con)
    c0, c1 = a["cohort"]
    if p:
        verdict = {"higher": "well above", "lower": "well below"}.get(p["outside"], "within the normal range of")
        print(
            f"\nLoans approved FY{c0}–FY{c1}: {p['observed']} charged off within {a['window_years']} years, against {p['expected']:.0f} expected "
            f"for its mix of loans (ratio {p['ratio']:.2f}, 95% interval {p['ci_low']:.2f}–{p['ci_high']:.2f}): {verdict} what its mix predicts."
        )
    else:
        print(f"\nFewer than 100 loans approved FY{c0}–FY{c1}, too few to compare charge-offs.")
    return 0


def cmd_risk(args) -> int:
    con = connect(args.cache)
    a = load(con)
    prog = a["programs"].get(args.program)
    if not prog:
        print(f"no {args.program} loans in the cohort", file=sys.stderr)
        return 1
    c0, c1 = a["cohort"]
    print(f"{args.program} loans approved FY{c0}–FY{c1}: {prog['charged_off']:,} of {prog['loans']:,} charged off within "
          f"{a['window_years']} years ({prog['rate']:.2f}%, 95% CI {prog['ci'][0]:.2f}–{prog['ci'][1]:.2f}%)\n")  # fmt: skip
    rows = [[r["label"][:40], f"{r['loans']:,}", f"{r['charged_off']:,}", f"{r['rate']:.1f}%", f"{r['ci'][0]:.1f}–{r['ci'][1]:.1f}%"]
            for r in prog["segments"][args.by]]  # fmt: skip
    print(_table([args.by.title(), "Loans", "Charged off", "Rate", "95% CI"], rows))
    m = a["multipliers"].get({"express": "express", "size": "size", "age": "age", "sector": "sector"}.get(args.by, ""), None)
    if m:
        print(
            f"\nAfter adjusting for program, industry, size, year, Express, business age and state, 7(a) and 504 together "
            f"(reference: {m['reference']}):"
        )
        print(
            _table(
                ["Level", "Multiplier", "Loans"],
                [[str(r["level"])[:40], f"{r['multiplier']:.2f}x", f"{r['loans']:,}"] for r in m["levels"]],
            )
        )
    return 0


def cmd_franchise(args) -> int:
    from .risk import cohort_loans

    con = connect(args.cache)
    a = load(con)
    loans = [x for x in cohort_loans(con, program="7a", cohort=tuple(a["cohort"])) if x["franchise"]]
    rx = re.compile(re.escape(args.query), re.I)
    hits = [x for x in loans if rx.search(x["franchise"])]
    if not hits:
        print(
            f"no franchise names match {args.query!r} among 7a loans approved FY{a['cohort'][0]}–FY{a['cohort'][1]}",
            file=sys.stderr,
        )
        return 1
    rows = sorted(rate_table(hits, lambda x: x["franchise"]), key=lambda r: -r["loans"])
    print(_table(["Franchise name as filed", "Loans", "Charged off", "Rate"],
                 [[r["group"][:44], r["loans"], r["charged_off"], f"{100 * r['rate']:.1f}%"] for r in rows]))  # fmt: skip
    k, n = sum(x["event"] for x in hits), len(hits)
    lo, hi = wilson(k, n)
    print(f"\nPooled: {k} of {n} charged off within {a['window_years']} years ({100 * k / n:.1f}%, 95% CI {100 * lo:.1f}–{100 * hi:.1f}%). "
          f"All 7(a) loans: {a['programs']['7a']['rate']:.1f}%. Check that every name above is the brand you mean.")  # fmt: skip
    return 0


def cmd_report(args) -> int:
    from .report import render

    con = connect(args.cache)
    with open(args.output, "w", encoding="utf-8") as fh:
        fh.write(render(con, load(con)))
    print(f"wrote {args.output}", file=sys.stderr)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        prog="sba-scout", description="Which lenders make SBA loans like yours, and how those loans performed."
    )
    ap.add_argument("--version", action="version", version=f"sba-scout {__version__}")
    ap.add_argument("--cache", default=CACHE, help=f"data folder (default {CACHE})")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("fetch", help="download SBA's loan files and build the database")
    p.add_argument("--since", type=int, default=2010, help="first fiscal year to load (default 2010)")
    p.set_defaults(fn=cmd_fetch)
    p = sub.add_parser("build", help="build the database from loan files already on disk")
    p.add_argument("files", nargs="+")
    p.set_defaults(fn=cmd_build)
    p = sub.add_parser("lenders", help="lenders that recently made loans like yours")
    p.add_argument("--state", required=True)
    p.add_argument("--county")
    p.add_argument("--naics", help="NAICS code, 2 to 6 digits")
    p.add_argument("--amount", type=float, help="loan amount you need")
    p.add_argument("--program", choices=["7a", "504"], default="7a")
    p.add_argument("--years", type=int, default=3, help="fiscal years of approvals to look at (default 3)")
    p.add_argument("--min", type=int, default=15, help="widen the search until at least this many comparable loans")
    p.add_argument("--top", type=int, default=15)
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_lenders)
    p = sub.add_parser("lender", help="one lender's SBA lending and how its loans performed")
    p.add_argument("query", help="name (or part of it) or lender key such as FDIC:6560")
    p.set_defaults(fn=cmd_lender)
    p = sub.add_parser("risk", help="charge-off rates by segment")
    p.add_argument("--program", choices=["7a", "504"], default="7a")
    p.add_argument("--by", choices=["fy", "sector", "size", "age", "express", "state"], default="sector")
    p.set_defaults(fn=cmd_risk)
    p = sub.add_parser("franchise", help="charge-off rate for a franchise brand (7a)")
    p.add_argument("query")
    p.set_defaults(fn=cmd_franchise)
    p = sub.add_parser("report", help="write a self-contained HTML report")
    p.add_argument("-o", "--output", default="sba_lender_scout.html")
    p.set_defaults(fn=cmd_report)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
