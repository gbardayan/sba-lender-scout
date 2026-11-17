import math
import random

import pytest

from sbascout.risk import (
    _years_after,
    byar,
    cohort_years,
    fit_main_effects,
    funnel,
    overdispersion,
    poisson_quantile,
    sector,
    size_band,
    wilson,
)


def test_wilson_interval():
    lo, hi = wilson(5, 100)
    assert (round(lo, 4), round(hi, 4)) == (0.0215, 0.1118)
    assert wilson(0, 0) == (0.0, 0.0)


def test_byar_is_close_to_the_exact_poisson_interval():
    # exact 95% limits for 10 events: 4.795 and 18.390 (Garwood); divide by E = 5
    lo, hi = byar(10, 5.0)
    assert lo == pytest.approx(4.795 / 5, abs=0.01) and hi == pytest.approx(18.390 / 5, abs=0.01)
    assert byar(0, 4.0)[0] == 0.0


def test_poisson_quantiles():
    assert poisson_quantile(5, 0.975) == 10 and poisson_quantile(5, 0.025) == 1
    assert poisson_quantile(1000, 0.975) == pytest.approx(1000 + 1.96 * math.sqrt(1000), abs=2)


def test_cohort_years_and_leap_days():
    assert cohort_years("2026-09-30") == (2010, 2016)
    assert cohort_years("2026-06-30") == (2010, 2015)
    assert _years_after("2016-02-29", 10).isoformat() == "2026-02-28"


def test_sector_and_size():
    assert sector("332710") == "31" and sector("452319") == "44" and sector("") == "??"
    assert size_band(150_000) == "$150k–$350k" and size_band(149_999) == "Up to $150k" and size_band(5e6) == "Over $2M"


def _loans(rng, n=6000, lender_effect=None):
    out = []
    for i in range(n):
        x = {
            "program": "7a",
            "sector": rng.choice(["44", "72", "62"]),
            "amount": rng.choice([50e3, 200e3, 800e3]),
            "fy": rng.choice([2010, 2014, 2016]),
            "express": rng.random() < 0.5,
            "age": rng.choice(["existing", "startup"]),
            "state": rng.choice(["IN", "VT"]),
            "lender_key": f"L{i % 20}",
        }
        p = (
            0.05
            * (1.6 if x["age"] == "startup" else 1)
            * (0.5 if x["sector"] == "62" else 1)
            * (1.4 if x["state"] == "IN" else 1)
        )
        if lender_effect:
            p *= lender_effect.get(x["lender_key"], 1)
        x["event"] = rng.random() < p
        out.append(x)
    return out


def test_main_effects_model_reproduces_every_margin_and_recovers_effects():
    rng = random.Random(7)
    loans = _loans(rng, 40000)
    m = fit_main_effects(loans)
    from sbascout.risk import expected_rate

    for field in ("age", "sector", "state"):
        for level in {x[field] for x in loans}:
            sub = [x for x in loans if x[field] == level]
            assert sum(expected_rate(m, x) for x in sub) == pytest.approx(sum(x["event"] for x in sub), rel=1e-4)
    age = m["multipliers"]["age"]["levels"]
    assert age["startup"][0] / age["existing"][0] == pytest.approx(1.6, rel=0.12)


def test_overdispersion_and_funnel():
    rng = random.Random(3)
    poisson_like = []
    for _ in range(400):
        e = rng.uniform(5, 200)
        o = sum(1 for _ in range(int(e * 20)) if rng.random() < 0.05)  # binomial, close to Poisson(e)
        poisson_like.append((o, e))
    phi, tau2 = overdispersion(poisson_like)
    assert phi < 1.3 and tau2 < 0.01
    spread = [(o * rng.choice([0.5, 1.0, 1.5]), e) for o, e in poisson_like]
    assert overdispersion(spread)[1] > 0.05
    lo, hi = funnel(100.0, 0.0, 1.959964)
    assert (round(lo, 3), round(hi, 3)) == (0.804, 1.196)
