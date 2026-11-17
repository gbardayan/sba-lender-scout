"""Self-contained HTML report: a lender finder by state and industry, charge-off rates, and the lender funnel."""

from __future__ import annotations

import html
import json
import math
import sqlite3
import statistics
from collections import defaultdict
from typing import Dict

from .risk import SECTORS, Z95, Z998, funnel, sector

TOP = 10


def _finder(con: sqlite3.Connection) -> Dict[str, object]:
    last = con.execute("SELECT max(approval_fy) FROM loans").fetchone()[0]
    first = last - 2
    perf = {r[0]: (r[1], r[2]) for r in con.execute("SELECT lender_key, ratio, outside FROM lender_performance")}
    groups: Dict[tuple, Dict[str, list]] = defaultdict(lambda: defaultdict(list))
    names: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
    places: Dict[str, str] = {}
    for r in con.execute(
        "SELECT program, project_state, naics, lender_key, lender_name, lender_city, lender_state, amount, rate, express "
        "FROM loans WHERE approval_fy >= ? AND status != 'cancelled' AND project_state != ''",
        (first,),
    ):
        k = r[3]
        names[k][r[4]] += 1
        places.setdefault(k, f"{(r[5] or '').title()}, {r[6]}")
        rec = (r[7] or 0.0, r[8], r[9])
        groups[(r[0], r[1], "all")][k].append(rec)
        if r[0] == "7a":
            groups[(r[0], r[1], sector(r[2]))][k].append(rec)
    out: Dict[str, list] = {}
    for (prog, state, sec), lenders in groups.items():
        rows = []
        for k, recs in sorted(lenders.items(), key=lambda kv: -len(kv[1]))[:TOP]:
            rates = [x[1] for x in recs if x[1]]
            p = perf.get(k)
            rows.append([
                max(names[k], key=names[k].get), places[k], len(recs), round(statistics.median(x[0] for x in recs)),
                round(statistics.median(rates), 2) if rates else None, round(100 * sum(x[2] for x in recs) / len(recs)),
                p[0] if p else None, p[1] if p else "",
            ])  # fmt: skip
        out[f"{prog}|{state}|{sec}"] = rows
    return {"years": [first, last], "groups": out}


def _esc(s: object) -> str:
    return html.escape(str(s), quote=True)


def render(con: sqlite3.Connection, a: Dict[str, object]) -> str:
    finder = _finder(con)
    states = sorted({k.split("|")[1] for k in finder["groups"]})
    p7 = a["programs"]["7a"]
    p504 = a["programs"].get("504")
    c0, c1 = a["cohort"]
    tau2 = a["overdispersion"]["tau2"]
    lenders = a["lenders"]
    high = [r for r in lenders if r["outside"] == "higher"]
    low = [r for r in lenders if r["outside"] == "lower"]
    total = con.execute("SELECT count(*) FROM loans WHERE status != 'cancelled'").fetchone()[0]
    fy_min, fy_max = con.execute("SELECT min(approval_fy), max(approval_fy) FROM loans").fetchone()
    seg = p7["segments"]
    mult = a["multipliers"]
    startup = next((r["multiplier"] for r in mult.get("age", {}).get("levels", []) if r["level"].startswith("Startup")), None)
    small, big = seg["size"][0], seg["size"][-1]
    lead = [f"Of 7(a) loans approved FY{c0}–FY{c1}, {p7['rate']:.1f}% were charged off within {a['window_years']} years."]
    first_lower = lambda t: t[:1].lower() + t[1:]  # noqa: E731
    lead.append(
        f"The smallest loans ({first_lower(small['label'])}) failed most often, {small['rate']:.1f}%, "
        f"against {big['rate']:.1f}% for the largest ({first_lower(big['label'])})."
    )
    if startup:
        lead.append(
            f"Startups' loans charged off {startup:.2f} times as often as established businesses' with the same size, industry, state and year."
        )
    if lenders:
        lead.append(
            f"Measured against what their mix of loans predicts, {len(high)} lenders' loans charged off well above the norm and {len(low)} well below."
        )
    lead_text = " ".join(lead)
    if lenders:
        emax = max(r["expected"] for r in lenders)
        emin = min(r["expected"] for r in lenders) * 0.8
        grid = [10 ** (math.log10(emin) + i * (math.log10(emax * 1.2) - math.log10(emin)) / 60) for i in range(61)]
    else:
        grid = []
    limits = {
        name: [[round(e, 2), *[round(v, 3) for v in funnel(e, tau2, z)]] for e in grid]
        for name, z in (("95", Z95), ("998", Z998))
    }

    def seg_rows(dim: str, adj: str = "") -> str:
        m = {r["level"]: r["multiplier"] for r in mult.get(adj, {}).get("levels", [])} if adj else {}
        out = []
        for r in seg[dim]:
            mm = m.get(r["label"])
            out.append(
                f"<tr><th scope=row>{_esc(r['label'])}</th><td>{r['loans']:,}</td><td>{r['rate']:.1f}%<span class=ci>{r['ci'][0]:.1f}–{r['ci'][1]:.1f}%</span></td>"
                + ((f"<td>{mm:.2f}×</td>" if mm is not None else '<td><span class="flag">too few</span></td>') if adj else "")
                + "</tr>"
            )
        return "".join(out)

    flag_rows = "".join(
        f"<tr><th scope=row>{_esc(r['lender'])}</th><td>{r['program']}</td><td>{r['loans']:,}</td><td>{r['observed']:,}</td><td>{r['expected']:,.0f}</td>"
        f"<td>{r['ratio']:.2f}<span class=ci>{r['ci'][0]:.2f}–{r['ci'][1]:.2f}</span></td></tr>"
        for r in sorted(high + low, key=lambda r: -r["ratio"])
    )
    state_opts = "".join(f'<option value="{s}"{" selected" if s == "IN" else ""}>{s}</option>' for s in states)
    sector_opts = '<option value="all">All industries</option>' + "".join(
        f'<option value="{k}">{_esc(v)}</option>' for k, v in sorted(SECTORS.items(), key=lambda kv: kv[1])
    )
    data = {
        "finder": finder,
        "fy": [[r["group"], r["rate"], r["ci"][0], r["ci"][1], r["loans"]] for r in seg["fy"]],
        "funnel": [
            [r["lender"], r["program"], r["loans"], r["observed"], r["expected"], r["ratio"], r["outside"]] for r in lenders
        ],
        "limits": limits,
    }
    payload = json.dumps(data, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SBA Lender Scout</title>
<meta name="description" content="Which lenders make SBA loans like yours where you are, and how SBA loans have performed, from SBA's loan-level data.">
<style>
:root {{
  color-scheme: light;
  --page: #f9f9f7; --surface: #fcfcfb; --ink: #0b0b0b; --ink-2: #52514e; --muted: #898781;
  --grid: #e1e0d9; --axis: #c3c2b7; --ring: rgba(11,11,11,0.10); --wash: rgba(11,11,11,0.04);
  --series-1: #2a78d6; --series-2: #eb6834; --series-3: #1baf7a; --link: #1c5cab;
}}
@media (prefers-color-scheme: dark) {{
  :root:not([data-theme="light"]) {{
    color-scheme: dark;
    --page: #0d0d0d; --surface: #1a1a19; --ink: #f0efec; --ink-2: #c3c2b7; --muted: #898781;
    --grid: #2c2c2a; --axis: #383835; --ring: rgba(255,255,255,0.10); --wash: rgba(255,255,255,0.05);
    --series-1: #3987e5; --series-2: #d95926; --series-3: #199e70; --link: #86b6ef;
  }}
}}
:root[data-theme="dark"] {{
  color-scheme: dark;
  --page: #0d0d0d; --surface: #1a1a19; --ink: #f0efec; --ink-2: #c3c2b7; --muted: #898781;
  --grid: #2c2c2a; --axis: #383835; --ring: rgba(255,255,255,0.10); --wash: rgba(255,255,255,0.05);
  --series-1: #3987e5; --series-2: #d95926; --series-3: #199e70; --link: #86b6ef;
}}
* {{ box-sizing: border-box; }}
html {{ -webkit-text-size-adjust: 100%; }}
body {{ margin: 0; background: var(--page); color: var(--ink); font: 16px/1.55 system-ui, -apple-system, "Segoe UI", sans-serif; }}
main {{ max-width: 960px; margin: 0 auto; padding: 40px 16px 64px; }}
h1 {{ font-size: 2rem; line-height: 1.15; margin: 0 0 8px; letter-spacing: -0.01em; }}
h2 {{ font-size: 1.3rem; line-height: 1.25; margin: 0 0 6px; }}
h3 {{ font-size: 1rem; margin: 22px 0 4px; }}
p {{ margin: 0 0 12px; max-width: 70ch; }}
a {{ color: var(--link); }}
:focus-visible {{ outline: 2px solid var(--series-1); outline-offset: 2px; }}
.sub {{ color: var(--ink-2); font-size: 1.05rem; margin-bottom: 4px; }}
.source {{ color: var(--muted); font-size: 0.85rem; margin-bottom: 28px; }}
.lead {{ font-size: 1.08rem; margin-bottom: 32px; }}
section {{ background: var(--surface); border: 1px solid var(--ring); border-radius: 10px; padding: 24px 20px; margin: 0 0 20px; }}
.note {{ color: var(--ink-2); font-size: 0.92rem; }}
.controls {{ display: flex; flex-wrap: wrap; gap: 10px; margin: 14px 0 8px; }}
select {{ font: inherit; font-size: 0.95rem; color: var(--ink); background: var(--page); border: 1px solid var(--axis); border-radius: 6px; padding: 7px 10px; max-width: 100%; }}
.seg {{ display: inline-flex; border: 1px solid var(--axis); border-radius: 6px; overflow: hidden; }}
.seg button {{ font: inherit; font-size: 0.95rem; background: var(--page); color: var(--ink-2); border: 0; padding: 7px 14px; cursor: pointer; }}
.seg button[aria-pressed="true"] {{ background: var(--series-1); color: #fff; }}
.tablewrap {{ overflow-x: auto; margin: 10px 0 4px; }}
table {{ border-collapse: collapse; width: 100%; font-size: 0.92rem; }}
table.wide {{ min-width: 640px; }}
th, td {{ text-align: left; padding: 7px 12px 7px 0; border-bottom: 1px solid var(--grid); vertical-align: top; }}
thead th {{ color: var(--muted); font-weight: 500; font-size: 0.82rem; border-bottom-color: var(--axis); }}
tbody th {{ font-weight: 500; }}
td {{ font-variant-numeric: tabular-nums; }}
.ci {{ display: block; color: var(--muted); font-size: 0.8rem; white-space: nowrap; }}
.flag {{ font-size: 0.8rem; color: var(--ink-2); display: block; }}
.count {{ color: var(--muted); font-size: 0.85rem; margin: 2px 0 6px; }}
.grid2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 0 28px; }}
.chart {{ position: relative; margin: 8px 0 6px; }}
.chart svg {{ display: block; width: 100%; overflow: visible; }}
.chart text {{ fill: var(--muted); font-size: 12px; font-variant-numeric: tabular-nums; }}
.legend {{ display: flex; flex-wrap: wrap; gap: 6px 18px; margin: 12px 0 4px; font-size: 0.9rem; color: var(--ink-2); }}
.legend span {{ display: inline-flex; align-items: center; gap: 8px; }}
.dot {{ width: 10px; height: 10px; border-radius: 50%; display: inline-block; }}
.dash {{ width: 18px; height: 0; border-top: 1px solid var(--axis); display: inline-block; }}
.dash.dotted {{ border-top-style: dashed; }}
.tip {{ position: absolute; pointer-events: none; background: var(--surface); color: var(--ink); border: 1px solid var(--ring); border-radius: 8px;
  padding: 8px 10px; font-size: 0.85rem; box-shadow: 0 4px 16px rgba(0,0,0,0.12); display: none; z-index: 2; max-width: min(320px, 100%); }}
.tip b {{ display: block; margin-bottom: 4px; }}
dl {{ margin: 8px 0 0; }}
dt {{ font-weight: 600; margin-top: 10px; }}
dd {{ margin: 2px 0 0; color: var(--ink-2); max-width: 70ch; }}
@media (max-width: 680px) {{ .grid2 {{ grid-template-columns: 1fr; }} }}
@media (max-width: 560px) {{
  h1 {{ font-size: 1.6rem; }} section {{ padding: 18px 14px; }}
  #finder {{ min-width: 0; }}
  #finder thead {{ display: none; }}
  #finder, #finder tbody {{ display: block; }}
  #finder tr {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px 10px; padding: 10px 0; border-bottom: 1px solid var(--grid); }}
  #finder th {{ grid-column: 1 / -1; border: 0; padding: 0; }}
  #finder td {{ border: 0; padding: 0; font-size: 0.88rem; }}
  #finder td::before {{ content: attr(data-label); display: block; color: var(--muted); font-size: 0.75rem; }}
}}
</style>
</head>
<body>
<main>
<h1>SBA lender scout</h1>
<p class="sub">Which lenders make SBA loans like yours, and how SBA loans have performed.</p>
<p class="source">{total:,} SBA 7(a) and 504 loans approved FY{fy_min} to FY{fy_max}, from SBA's loan-level data as of {a["as_of"]}.</p>

<p class="lead">{_esc(lead_text)}</p>

<section aria-labelledby="h-find">
<h2 id="h-find">Find lenders</h2>
<p class="note">The lenders that approved the most SBA loans in a state and industry in FY{finder["years"][0]}–FY{finder["years"][1]}. For a specific county, NAICS code and loan amount, use <code>sba-scout lenders</code>.</p>
<div class="controls">
<div class="seg" role="group" aria-label="Program"><button type="button" data-p="7a" aria-pressed="true">7(a)</button><button type="button" data-p="504" aria-pressed="false">504</button></div>
<select id="st" aria-label="State">{state_opts}</select>
<select id="sec" aria-label="Industry">{sector_opts}</select>
</div>
<p class="count" id="fcount" aria-live="polite"></p>
<div class="tablewrap"><table class="wide" id="finder">
<thead><tr><th scope=col>Lender</th><th scope=col>Loans</th><th scope=col>Median loan</th><th scope=col>Median rate</th><th scope=col>Express</th><th scope=col>Charge-offs vs mix</th></tr></thead>
<tbody></tbody></table></div>
<p class="note">Charge-offs vs mix compares the lender's older loans (FY{c0}–FY{c1}) with what their size, industry, state, year and type predict: 1.00 is the norm. It reflects the lender that holds the loans today, which after a merger is not always the lender that made them.</p>
</section>

<section aria-labelledby="h-perf">
<h2 id="h-perf">How often loans were charged off</h2>
<p class="note">Share of disbursed 7(a) loans charged off within {a["window_years"]} years of approval, by approval year. SBA charges a loan off only after the lender has finished collecting, a median of almost five years after approval, so shorter windows miss half the losses.</p>
<div class="chart" id="fy"><div class="tip" id="fy-tip" role="status"></div></div>
<div class="grid2">
<div><h3>By loan size</h3><div class="tablewrap"><table><thead><tr><th scope=col>Loan size</th><th scope=col>Loans</th><th scope=col>Charged off</th><th scope=col>Adjusted</th></tr></thead><tbody>{seg_rows("size", "size")}</tbody></table></div></div>
<div><h3>By business age</h3><div class="tablewrap"><table><thead><tr><th scope=col>Business</th><th scope=col>Loans</th><th scope=col>Charged off</th><th scope=col>Adjusted</th></tr></thead><tbody>{seg_rows("age", "age")}</tbody></table></div></div>
</div>
<h3>By industry</h3>
<div class="tablewrap"><table class="wide"><thead><tr><th scope=col>Industry</th><th scope=col>Loans</th><th scope=col>Charged off</th><th scope=col>Adjusted</th></tr></thead><tbody>{seg_rows("sector", "sector")}</tbody></table></div>
<p class="note">Adjusted: how often loans in the group charged off relative to the most common group, holding the other factors (program, industry, loan size, approval year, Express, business age and state) fixed. Ranges are 95% confidence intervals.{f" 504 loans, where SBA's share sits behind a bank's first mortgage, charged off at {p504['rate']:.1f}%." if p504 else ""}</p>
</section>

<section aria-labelledby="h-funnel">
<h2 id="h-funnel">Lenders against their loan mix</h2>
<p class="note">Each dot is a lender with at least 100 loans approved FY{c0}–FY{c1}: charge-offs observed, divided by the number its loans' size, industry, state, year and type predict. Bigger lenders sit to the right, where chance moves the ratio less. Lenders outside the outer funnel differ from their mix by more than chance and ordinary lender-to-lender variation explain.</p>
<div class="legend"><span><i class="dot" style="background:var(--series-2)"></i>Well above</span><span><i class="dot" style="background:var(--series-1)"></i>Well below</span><span><i class="dot" style="background:var(--axis)"></i>Within the funnel</span><span><i class="dash"></i>99.8% limits</span><span><i class="dash dotted"></i>95% limits</span></div>
<div class="chart" id="funnel"><div class="tip" id="funnel-tip" role="status"></div></div>
<div class="tablewrap"><table class="wide"><thead><tr><th scope=col>Lender outside the funnel</th><th scope=col>Program</th><th scope=col>Loans</th><th scope=col>Charged off</th><th scope=col>Expected</th><th scope=col>Ratio</th></tr></thead><tbody>{flag_rows}</tbody></table></div>
<p class="note">A ratio above 1 can come from where and to whom a lender lends in ways the model does not see, from loans it acquired in a merger, or from how it underwrites. It is a reason to ask questions, not a verdict.</p>
</section>

<section aria-labelledby="h-method">
<h2 id="h-method">How this was made</h2>
<dl>
<dt>Data</dt><dd>SBA's <a href="https://data.sba.gov/dataset/7a-504-foia">7(a) and 504 loan-level files</a>, one row per approved loan, published under FOIA and refreshed quarterly. Borrower names and street addresses are dropped when the files are loaded. Cancelled loans are left out everywhere; outstanding loans show as "exempt" in the files because SBA withholds their status.</dd>
<dt>Charge-off rate</dt><dd>Disbursed loans approved FY{c0}–FY{c1}, the years observed for the full {a["window_years"]}-year window. A loan counts when SBA charged it off within {a["window_years"]} years of approval; loans paid off early stay in the denominator.</dd>
<dt>Expected charge-offs</dt><dd>A multiplicative model with program, industry, loan size, approval year, SBA Express, business age and state, fitted to all {p7["loans"] + (p504["loans"] if p504 else 0):,} cohort loans by iterative proportional fitting, gives each loan an expected chance of charge-off. A lender's expected count is the sum over its loans.</dd>
<dt>The funnel</dt><dd>Limits around 1 widen for smaller lenders (Poisson noise) and include the variation between lenders that the model leaves unexplained, estimated by Spiegelhalter's additive random-effects method (overdispersion φ = {a["overdispersion"]["phi"]}, τ² = {tau2}). Lenders under the Federal Deposit Insurance Corporation's name hold failed banks' loans and are left out.</dd>
</dl>
</section>
</main>
<script id="data" type="application/json">{payload}</script>
<script>
(() => {{
  const D = JSON.parse(document.getElementById('data').textContent);
  const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const NS = 'http://www.w3.org/2000/svg';
  const el = (t, a, p) => {{ const e = document.createElementNS(NS, t); for (const k in a) e.setAttribute(k, a[k]); if (p) p.appendChild(e); return e; }};
  const esc = s => String(s).replace(/[&<>"]/g, c => ({{'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}}[c]));
  const money = v => '$' + Math.round(v).toLocaleString('en-US');

  // ---- finder ----
  let program = '7a';
  const st = document.getElementById('st'), sec = document.getElementById('sec'), tb = document.querySelector('#finder tbody'), fc = document.getElementById('fcount');
  function renderFinder() {{
    sec.disabled = program === '504';
    const key = program + '|' + st.value + '|' + (program === '504' ? 'all' : sec.value);
    const rows = D.finder.groups[key] || [];
    fc.textContent = rows.length ? 'Top ' + rows.length + ' ' + (program === '504' ? 'development companies (CDCs)' : 'lenders') + ' by loans approved' : 'No loans approved in these years for this choice.';
    tb.innerHTML = rows.map(r => '<tr><th scope=row>' + esc(r[0]) + '<span class="flag">' + esc(r[1]) + '</span></th><td data-label="Loans">' + r[2] + '</td><td data-label="Median loan">' + money(r[3]) + '</td><td data-label="Median rate">' +
      (r[4] == null ? '' : r[4].toFixed(2) + '%') + '</td><td data-label="Express">' + r[5] + '%</td><td data-label="Charge-offs vs mix">' + (r[6] == null ? '<span class="flag">too few older loans</span>' :
      r[6].toFixed(2) + (r[7] ? '<span class="flag">well ' + (r[7] === 'higher' ? 'above' : 'below') + ' its mix</span>' : '')) + '</td></tr>').join('');
  }}
  document.querySelectorAll('.seg button').forEach(b => b.addEventListener('click', () => {{
    program = b.dataset.p; document.querySelectorAll('.seg button').forEach(x => x.setAttribute('aria-pressed', String(x === b))); renderFinder();
  }}));
  [st, sec].forEach(c => c.addEventListener('input', renderFinder));
  renderFinder();

  // ---- charge-off rate by approval year ----
  const fyBox = document.getElementById('fy'), fyTip = document.getElementById('fy-tip');
  function drawFY() {{
    fyBox.querySelectorAll('svg').forEach(n => n.remove());
    const W = fyBox.clientWidth, H = 220, m = {{l: 40, r: 8, t: 16, b: 28}};
    const maxY = Math.ceil(Math.max(...D.fy.map(r => r[3])) / 2) * 2;
    const svg = el('svg', {{viewBox: `0 0 ${{W}} ${{H}}`, height: H, role: 'img', 'aria-label': 'Charge-off rate within ten years by approval year'}});
    fyBox.insertBefore(svg, fyTip);
    const y = v => m.t + (H - m.t - m.b) * (1 - v / maxY);
    for (let v = 0; v <= maxY; v += 2) {{
      el('line', {{x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), stroke: v === 0 ? css('--axis') : css('--grid')}}, svg);
      el('text', {{x: m.l - 8, y: y(v) + 4, 'text-anchor': 'end'}}, svg).textContent = v + '%';
    }}
    const n = D.fy.length, slot = (W - m.l - m.r) / n, bw = Math.min(56, slot * 0.6);
    D.fy.forEach((r, i) => {{
      const cx = m.l + slot * (i + 0.5), top = y(r[1]), h = y(0) - top;
      el('path', {{d: `M${{cx - bw / 2}},${{y(0)}}V${{top + 4}}Q${{cx - bw / 2}},${{top}} ${{cx - bw / 2 + 4}},${{top}}H${{cx + bw / 2 - 4}}Q${{cx + bw / 2}},${{top}} ${{cx + bw / 2}},${{top + 4}}V${{y(0)}}Z`, fill: css('--series-1')}}, svg);
      el('text', {{x: cx, y: top - 6, 'text-anchor': 'middle', style: 'fill:var(--ink)'}}, svg).textContent = r[1].toFixed(1) + '%';
      el('text', {{x: cx, y: H - 8, 'text-anchor': 'middle'}}, svg).textContent = 'FY' + String(r[0]).slice(2);
      const hit = el('rect', {{x: cx - slot / 2, y: m.t, width: slot, height: H - m.t - m.b, fill: 'transparent'}}, svg);
      hit.addEventListener('pointerenter', () => {{
        fyTip.innerHTML = '<b>FY' + r[0] + '</b><br>' + r[1].toFixed(2) + '% of ' + r[4].toLocaleString('en-US') + ' loans<br>95% CI ' + r[2].toFixed(2) + '–' + r[3].toFixed(2) + '%';
        fyTip.style.display = 'block'; fyTip.style.left = Math.min(Math.max(0, cx - 70), W - 160) + 'px'; fyTip.style.top = '0px';
      }});
      hit.addEventListener('pointerleave', () => fyTip.style.display = 'none');
    }});
  }}

  // ---- funnel plot ----
  const fBox = document.getElementById('funnel'), fTip = document.getElementById('funnel-tip');
  function drawFunnel() {{
    fBox.querySelectorAll('svg').forEach(n => n.remove());
    const W = fBox.clientWidth, H = W < 560 ? 300 : 380, m = {{l: 44, r: 10, t: 12, b: 40}};
    if (!D.funnel.length) {{ fBox.textContent = 'No lender has enough older loans to compare.'; return; }}
    const xs = D.funnel.map(r => r[4]), x0 = Math.log10(Math.min(...xs) * 0.8), x1 = Math.log10(Math.max(...xs) * 1.2);
    const yMax = Math.min(8, Math.ceil(Math.max(...D.funnel.map(r => r[5])))), yMin = 0;
    const x = e => m.l + (W - m.l - m.r) * (Math.log10(e) - x0) / (x1 - x0), y = v => m.t + (H - m.t - m.b) * (1 - (Math.min(v, yMax) - yMin) / (yMax - yMin));
    const svg = el('svg', {{viewBox: `0 0 ${{W}} ${{H}}`, height: H, role: 'img', 'aria-label': 'Funnel plot of lender charge-off ratios against expected charge-offs'}});
    fBox.insertBefore(svg, fTip);
    for (let v = 0; v <= yMax; v += 1) {{
      el('line', {{x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), stroke: v === 1 ? css('--axis') : css('--grid')}}, svg);
      el('text', {{x: m.l - 8, y: y(v) + 4, 'text-anchor': 'end'}}, svg).textContent = v === 0 ? '0' : v + '×';
    }}
    [1, 3, 10, 30, 100, 300, 1000].filter(e => Math.log10(e) >= x0 && Math.log10(e) <= x1).forEach(e => el('text', {{x: x(e), y: H - m.b + 18, 'text-anchor': 'middle'}}, svg).textContent = e);
    el('text', {{x: W - m.r, y: H - 4, 'text-anchor': 'end'}}, svg).textContent = 'expected charge-offs (log scale)';
    [['998', ''], ['95', '4 3']].forEach(([k, dash]) => [1, 2].forEach(j => {{
      const d = D.limits[k].map((p, i) => (i ? 'L' : 'M') + x(p[0]) + ',' + y(p[j])).join('');
      el('path', {{d, fill: 'none', stroke: css('--axis'), 'stroke-width': 1, 'stroke-dasharray': dash}}, svg);
    }}));
    const colors = {{higher: css('--series-2'), lower: css('--series-1'), '': css('--axis')}};
    const pts = D.funnel.map(r => ({{r, cx: x(r[4]), cy: y(r[5])}}));
    pts.sort((a, b) => (a.r[6] ? 1 : 0) - (b.r[6] ? 1 : 0)).forEach(p => el('circle', {{cx: p.cx, cy: p.cy, r: p.r[6] ? 4.5 : 3.5, fill: colors[p.r[6]], stroke: css('--surface'), 'stroke-width': 1.5}}, svg));
    const hit = el('rect', {{x: m.l, y: m.t, width: W - m.l - m.r, height: H - m.t - m.b, fill: 'transparent'}}, svg);
    hit.addEventListener('pointermove', ev => {{
      const b = svg.getBoundingClientRect(), mx = ev.clientX - b.left, my = ev.clientY - b.top;
      let best = null, bd = 400;
      for (const p of pts) {{ const d = (p.cx - mx) ** 2 + (p.cy - my) ** 2; if (d < bd) {{ bd = d; best = p; }} }}
      if (!best) {{ fTip.style.display = 'none'; return; }}
      const r = best.r;
      fTip.innerHTML = '<b>' + esc(r[0]) + '</b>' + r[1] + ', ' + r[2].toLocaleString('en-US') + ' loans<br>' + r[3].toLocaleString('en-US') + ' charged off, ' + Math.round(r[4]).toLocaleString('en-US') + ' expected<br>Ratio ' + r[5].toFixed(2) + (r[6] ? ', well ' + (r[6] === 'higher' ? 'above' : 'below') + ' its mix' : '');
      fTip.style.display = 'block'; fTip.style.left = Math.min(best.cx + 10, W - fTip.offsetWidth - 4) + 'px'; fTip.style.top = Math.max(0, best.cy - 70) + 'px';
    }});
    hit.addEventListener('pointerleave', () => fTip.style.display = 'none');
  }}
  const draw = () => {{ drawFY(); drawFunnel(); }};
  draw();
  let t; addEventListener('resize', () => {{ clearTimeout(t); t = setTimeout(draw, 120); }});
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', draw);
}})();
</script>
</body>
</html>
"""
