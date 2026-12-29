import json

import pytest

from scanner import claude_trader as ct


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(ct, "BOOK", tmp_path / "claude_portfolio.json")
    monkeypatch.setattr(ct, "DATA", tmp_path / "data.json")

    def prices(**px):
        (tmp_path / "data.json").write_text(json.dumps({"data_date": "2026-12-29", "quotes": {"SPY": {"price": px.pop("SPY", 500)}},
                                                        "rows": [{"ticker": t, "price": p} for t, p in px.items()]}))
    return prices


def test_buy_sell_and_limits(setup):
    setup(AAA=100.0, BBB=50.0)
    ct.main(["buy", "AAA", "20000", "test"])
    with pytest.raises(SystemExit, match="limit"):
        ct.main(["buy", "AAA", "5000", "too big"])
    with pytest.raises(SystemExit, match="No price"):
        ct.main(["buy", "ZZZ", "100", "unknown"])
    b = ct.load_book()
    assert b["cash"] == 80_000 and b["positions"]["AAA"]["shares"] == 200 and b["spy_start"] == 500
    setup(AAA=110.0, BBB=50.0, SPY=510)
    ct.main(["sell", "AAA", "100", "half"])
    b = ct.load_book()
    assert b["trades"][-1]["pnl"] == 1000 and b["positions"]["AAA"]["shares"] == 100
    v = ct.mark(b, *ct.load_prices())
    assert v["total"] == 80_000 + 11_000 + 11_000 and v["spy_return_pct"] == 2.0
    ct.main(["sell", "AAA", "all", "rest"])
    assert "AAA" not in ct.load_book()["positions"]
