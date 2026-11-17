import json

from sbascout.cli import main


def test_lenders_json(cache, capsys):
    assert main(["--cache", cache, "lenders", "--state", "IN", "--naics", "72", "--amount", "250000", "--json"]) == 0
    res = json.loads(capsys.readouterr().out)
    assert res["program"] == "7a" and res["criteria"]


def test_lenders_table(cache, capsys):
    assert main(["--cache", cache, "lenders", "--state", "VT"]) == 0
    out = capsys.readouterr().out
    assert "comparable 7a loans" in out and "Charge-offs vs mix" in out


def test_lender_risk_franchise(cache, capsys):
    assert main(["--cache", cache, "lender", "Bank"]) == 0
    assert main(["--cache", cache, "risk", "--by", "size"]) == 0
    out = capsys.readouterr().out
    assert "charged off within 10 years" in out and "Up to $150k" in out
    assert main(["--cache", cache, "lender", "no such lender anywhere"]) == 1


def test_report(cache, tmp_path):
    out = tmp_path / "scout.html"
    assert main(["--cache", cache, "report", "-o", str(out)]) == 0
    html = out.read_text(encoding="utf-8")
    assert html.startswith("<!doctype html>") and "<title>SBA Lender Scout</title>" in html and 'src="http' not in html
