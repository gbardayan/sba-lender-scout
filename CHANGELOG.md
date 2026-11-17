# Changelog

## 0.1.0 (2026-11-18)

First release.

- `sba-scout fetch | build | lenders | lender | risk | franchise | report` over SBA's 7(a) and 504 loan files, stored in a local SQLite database with borrower names and street addresses dropped.
- Lender finder that widens industry, place and loan size one step at a time until enough comparable recent loans exist, and says which step it used.
- Ten-year charge-off rates by segment with Wilson intervals, and adjusted multipliers from a main-effects model fitted by iterative proportional fitting.
- Lender comparison by indirect standardization, Byar intervals and an overdispersion-adjusted funnel (Spiegelhalter 2005).
- Self-contained HTML report with a state and industry lender finder and the lender funnel plot.
