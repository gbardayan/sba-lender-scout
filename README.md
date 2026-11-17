# sba-lender-scout

[![ci](https://gh.hhj520.top/GITHUB_USER/sba-lender-scout/actions/workflows/ci.yml/badge.svg)](https://gh.hhj520.top/GITHUB_USER/sba-lender-scout/actions/workflows/ci.yml)

A small business that needs an SBA loan usually starts by asking which banks actually make loans like that, nearby. Small business advisors spend hours on the same question. sba-lender-scout answers it from SBA's own loan-level records, about a million 7(a) and 504 loans since FY2010. It also answers the follow-up: how those lenders' loans have performed, judged against what their mix of loans predicts.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/funnel-dark.png">
  <img alt="Funnel plot: each dot is a lender, placed by expected charge-offs (log scale) and the ratio of observed to expected charge-offs; most lenders fall inside the funnel around 1, 16 sit well above it and 3 well below." src="docs/funnel-light.png">
</picture>

The full report has a lender finder by state and industry, charge-off rates by segment, and this funnel plot. It is at [`docs/index.html`](docs/index.html) and published at https://GITHUB_USER.github.io/sba-lender-scout/.

## Find lenders for a specific loan

```
$ sba-scout lenders --state IN --county Marion --naics 722511 --amount 350000 --top 6
22 comparable 7a loans approved FY2024–FY2026 (Marion County, IN, NAICS 7225, $175,000 to $700,000), 15 lenders

Lender                             Based in        Like yours  In state    Median    Rate  Years  Express  Charge-offs vs mix
---------------------------------  --------------  ----------  --------  --------  ------  -----  -------  ------------------
The Huntington National Bank       Columbus, OH             6       638  $448,250  10.38%   10.0       0%                1.03
Northeast Bank                     Lewiston, ME             2        77  $350,000  10.38%   10.0       0%                1.38
Live Oak Banking Company           Wilmington, NC           2        66  $500,000  11.00%   10.0       0%                0.60
Old National Bank                  Evansville, IN           1        82  $537,000   7.75%    9.9       0%                0.94
Citizens State Bank of New Castle  New Castle, IN           1        72  $559,000   9.50%   10.0       0%
KeyBank National Association       Cleveland, OH            1        69  $306,000  10.00%   10.0       0%                0.68
```

Comparable loans are recent approvals (the last three fiscal years by default) in the same program, place, industry and size range. Too few is common in a single county for a 6-digit NAICS code, so the search widens one step at a time and says which step it stopped at. Here, full-service restaurants (722511) had too few loans in Marion County, so it widened to restaurants generally (7225). The steps run in this order:

1. The full NAICS code in the county
2. Shorter codes (4, 3, then 2 digits) in the county
3. The same codes statewide
4. Any loan size
5. Any industry

For each lender the output shows:

- how many comparable loans it made, and its SBA loans in the state overall
- the median loan, rate and term
- its share of SBA Express loans, which use a faster, smaller-dollar process
- how its older loans performed

`--program 504` lists the certified development companies instead. `--json` gives the full result.

## What the loan records show

These figures use SBA's files as of 2026-09-30: 1,068,994 loans approved FY2010–FY2026, of which 933,985 were not cancelled.

**10.** That is the window, in years. SBA charges a loan off only after the lender has finished collecting on it, a median of 4.8 years after approval for 7(a) loans approved FY2010–FY2013. Only 52% of the charge-offs that eventually happen fall within five years of approval, against 93% within ten. A five-year window mostly measures how fast lenders liquidate, so every rate here is "charged off within ten years of approval". It covers loans approved FY2010–FY2016, the years observed that long.

| 7(a) loans approved FY2010–FY2016 | Loans | Charged off within 10 years | Adjusted multiplier |
|---|---:|---:|---:|
| All 7(a) | 323,012 | 6.6% (6.5–6.7) | |
| Up to $150k | 173,440 | 7.5% | 1.00 |
| $150k–$350k | 63,970 | 6.9% | 0.82 |
| $350k–$1M | 54,087 | 5.1% | 0.60 |
| $1M–$2M | 20,977 | 4.2% | 0.50 |
| Over $2M | 10,538 | 3.5% | 0.42 |
| Existing business | 217,030 | 5.9% | 1.00 |
| Startup | 46,876 | 8.3% | 1.33 |
| New business (2 years or less) | 36,113 | 7.9% | 1.28 |
| SBA Express | 170,531 | 6.9% | 0.85 |
| Standard 7(a) | 152,481 | 6.3% | 1.00 |

The **adjusted multiplier** holds the other factors fixed: program, industry, loan size, approval year, Express, business age and state. It explains one apparent contradiction. Express loans charge off more often than standard 7(a) loans overall (6.9% against 6.3%), but only because they are smaller. At the same size, industry, state and year, they charge off 15% *less* often.

504 loans, where SBA's share sits behind a bank's first mortgage, charged off at 1.6% (43,338 loans). `sba-scout risk --by sector|size|age|express|state|fy` prints any of these tables, and [`analysis/charge_off_rates.csv`](analysis/charge_off_rates.csv) has them all.

## Lenders against their loan mix

A lender that makes many small startup loans in a high-default state should charge off more than one making large real estate loans in Montana. So lenders are compared with themselves, through indirect standardization:

1. **Expected chance of charge-off.** A multiplicative main-effects model (program, industry, size, approval year, Express, business age, state) is fitted to all 366,350 cohort loans by iterative proportional fitting. It gives each loan an expected chance of charge-off.
2. **Expected count.** A lender's expected count is the sum over its loans.
3. **Ratio.** Observed over expected says whether its loans did better or worse than its mix predicts. The intervals are Byar's approximation to the exact Poisson interval.
4. **Funnel.** Lenders genuinely differ for reasons no model captures, such as local economies, collateral practice, or loans acquired in mergers. So the funnel that separates real differences from noise includes that between-lender variation, estimated by [Spiegelhalter's](https://doi.org/10.1002/sim.1970) additive random-effects method (overdispersion φ = 2.65, τ² = 0.039). Without it, pure Poisson limits would flag 60 of the 447 lenders, among them Wells Fargo for a ratio of 1.08.

447 lenders made at least 100 loans in FY2010–FY2016.

**Well above** what their mix predicts (16 lenders), including:

| Lender | Loans | Observed / expected |
|---|---:|---:|
| VelocitySBA | 4,940 | 2.15 |
| Celtic Bank | 3,935 | 2.74 |
| Byline Bank | 1,738 | 1.99 |
| Newtek Small Business Finance | 1,299 | 1.74 |

**Well below** (3 lenders):

| Lender | Loans | Observed / expected |
|---|---:|---:|
| Enterprise Bank & Trust | 2,034 | 0.29 |
| Open Bank | 736 | 0.18 |
| Covington County Bank | 289 | 0.00 |

The largest lenders (Wells Fargo, JPMorgan Chase, Huntington, U.S. Bank) all sit within the funnel. Every lender's numbers are in [`analysis/lender_performance.csv`](analysis/lender_performance.csv), and `sba-scout lender NAME` prints one lender's history and result.

Read these as questions, not verdicts:

- They describe loans approved 2010–2016, not current underwriting.
- SBA's files name the lender that holds a loan today, so a bank that bought another inherits its loans.
- The model does not see credit scores, collateral values or local conditions below the state level.
- The Federal Deposit Insurance Corporation, which holds failed banks' loans, is left out.

## Quick start

```
pip install -e .
sba-scout fetch                     # downloads SBA's FY2010+ loan files (about 500 MB) and builds the database
sba-scout lenders --state IN --naics 811111 --amount 150000
sba-scout lender "Old National"     # one lender's SBA lending by year, states, industries and performance
sba-scout risk --by size            # charge-off rates and adjusted multipliers
sba-scout franchise "anytime fitness"
sba-scout report -o scout.html      # the self-contained HTML report
```

- The database lives in `~/.cache/sba-lender-scout`, or `$SBASCOUT_CACHE` if set.
- Building takes under a minute.
- `sba-scout build FILES...` builds from loan files already on disk.
- `fetch --since 2000` adds older files.

The package needs Python 3.9 or later and nothing outside the standard library.

**Franchises.** Franchise names in SBA's files are not consistent. The same brand appears as "SUBWAY", "SUBWAY SANDWICH SHOP" and "Subway", under three franchise codes. So `sba-scout franchise` pools every name that matches your text and lists the variants, and you can check they are the brand you mean.

## Data handling

- **Source.** SBA's [7(a) and 504 loan-level files](https://data.sba.gov/dataset/7a-504-foia), one row per approved loan, published under FOIA and refreshed quarterly. `fetch` reads the dataset page for the newest files rather than hard-coding their names, which change every quarter.
- **Privacy.** Borrower names and street addresses are dropped on load. Nothing in the tool needs them, and many borrowers are sole proprietors.
- **Loan status.** SBA withholds the status of outstanding loans, which appear as `EXEMPT`. They count as not charged off, which is right for a fixed window once the window has passed. Cancelled and undisbursed loans are left out. So are 21 loans marked charged off with no date, because their timing is unknown.
- **Lender identity.** Lenders are matched by FDIC certificate, NCUA charter, or, for non-bank lenders and CDCs, by name.
- **Business age.** SBA changed the business-age categories in FY2020. Both sets are mapped onto startup, new (two years or less), existing, change of ownership and not reported.

## Development

```
pip install -e ".[dev]"
pytest              # 21 offline tests on a 6,114-loan sample (all Vermont loans, 10% of Indiana's)
pytest -m network   # checks that SBA's dataset page still lists the loan files
ruff check src tests tools && ruff format --check src tests tools
python tools/make_fixture.py ~/.cache/sba-lender-scout    # rebuild the test sample
python tools/export_tables.py ~/.cache/sba-lender-scout   # rebuild analysis/
```

The tests check the following:

- the interval methods against published values
- the main-effects fit, which must reproduce every margin and recover a planted effect
- the overdispersion estimate on Poisson and overdispersed data
- the search ladder
- every command on the sample

CI runs the offline tests on Python 3.9, 3.11 and 3.13.

## License

The code is under the Apache License 2.0. The loan records are U.S. Government works published by SBA; see [NOTICE](NOTICE). Nothing here is lending, credit or investment advice.
