from sbascout.lenders import describe, find, ladder


def test_ladder_widens_industry_then_place_then_size():
    steps = ladder("MARION", "722511", 350000.0)
    assert [(s["county"], s["naics"], bool(s["band"])) for s in steps[:5]] == [
        ("MARION", "722511", True),
        ("MARION", "7225", True),
        ("MARION", "722", True),
        ("MARION", "72", True),
        (None, "722511", True),
    ]
    assert steps[-1] == {"county": None, "naics": None, "band": None}
    assert ladder(None, None, None) == [{"county": None, "naics": None, "band": None}]


def test_describe():
    s = {"county": None, "naics": "72", "band": (0.5, 2.0)}
    assert describe(s, "IN", 100000) == "anywhere in IN, NAICS 72 (Accommodation and food services), $50,000 to $200,000"


def test_find_widens_until_enough_comparables(con):
    res = find(con, "IN", county="Marion", naics="722511", amount=350000, years=3, min_comparables=5)
    assert res["comparables"] >= 5 and res["lenders"]
    assert res["lenders"] == sorted(res["lenders"], key=lambda x: (-x["comparable_loans"], -x["statewide_loans"]))
    assert abs(sum(x["share"] for x in res["lenders"]) - 1) < 0.02 or res["lenders_found"] > len(res["lenders"])


def test_find_504_lists_development_companies(con):
    res = find(con, "VT", program="504", years=5, min_comparables=1)
    assert res["program"] == "504" and all(x["lender_key"].startswith("NAME:") for x in res["lenders"])
