import json

import pytest

from scanner import claude_trader as ct


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(ct, "BOOK", tmp_path / "claude_portfolio.json")
    monkeypatch.setattr(ct, "SHORT_BOOK", tmp_path / "claude_short_portfolio.json")
    monkeypatch.setattr(ct, "DATA", tmp_path / "data.json")

    def prices(death=None, **px):
        (tmp_path / "data.json").write_text(json.dumps({"data_date": "2026-12-29", "quotes": {"SPY": {"price": px.pop("SPY", 500)}},
                                                        "rows": [{"ticker": t, "price": p} for t, p in px.items()],
                                                        "death_rows": [{"ticker": t, "price": p} for t, p in (death or {}).items()]}))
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


def test_short_book(setup):
    setup(death={"DDD": 50.0, "EEE": 20.0}, AAA=100.0)
    with pytest.raises(SystemExit, match="death-cross list"):
        ct.main(["--book", "short", "short", "AAA", "1000", "not a death cross"])
    with pytest.raises(SystemExit, match="isn't available"):
        ct.main(["--book", "short", "buy", "DDD", "1000", "wrong verb"])
    ct.main(["--book", "short", "short", "DDD", "20000", "broke down"])
    b = ct.load_book("short")
    assert b["cash"] == 120_000 and b["positions"]["DDD"]["shares"] == 400
    assert not ct.BOOK.exists()                                   # the long book is untouched
    setup(death={"EEE": 20.0}, DDD=40.0)                          # DDD fell: the short is winning
    v = ct.valuation(b, ct.load_prices()[0])
    assert v["total"] == 120_000 - 16_000 and v["positions"][0]["pnl"] == 4_000
    ct.main(["--book", "short", "cover", "DDD", "all", "took profit"])
    b = ct.load_book("short")
    assert b["cash"] == 104_000 and not b["positions"] and b["trades"][-1]["pnl"] == 4_000


def test_short_book_no_leverage(setup):
    setup(death={f"D{i}": 10.0 for i in range(6)})
    for i in range(5):
        ct.main(["--book", "short", "short", f"D{i}", "20000", "x"])
    with pytest.raises(SystemExit, match="no leverage"):
        ct.main(["--book", "short", "short", "D5", "1000", "too much"])
