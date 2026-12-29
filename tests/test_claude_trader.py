import json

import pytest

from scanner import claude_trader as ct


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(ct, "BOOK", tmp_path / "claude_portfolio.json")
    monkeypatch.setattr(ct, "SHORT_BOOK", tmp_path / "claude_short_portfolio.json")
    monkeypatch.setattr(ct, "DATA", tmp_path / "data.json")
    monkeypatch.setattr(ct.config, "COST_PCT", 0.0)       # the older tests check exact cash; costs get their own test
    monkeypatch.setattr(ct.config, "BORROW_PCT_YR", 0.0)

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


def test_costs_and_borrow_fee(setup, monkeypatch):
    monkeypatch.setattr(ct.config, "COST_PCT", 0.1)
    monkeypatch.setattr(ct.config, "BORROW_PCT_YR", 3.65)
    setup(AAA=100.0)
    ct.main(["buy", "AAA", "10000", "x"])
    assert ct.load_book()["cash"] == 100_000 - 10_000 - 10
    b, (px, _) = ct.load_book(), ct.load_prices()
    out = ct.sell(b, px, "2026-12-30", "AAA", "all", "flat")
    assert b["trades"][-1]["pnl"] == -20                     # 0.1% to open + 0.1% to close
    setup(death={"DDD": 50.0})
    s = ct.load_book("short"); s["kind"] = "short"
    ct.short(s, ct.load_prices()[0], "2026-12-29", "DDD", 10_000, "x")
    s["started"] = "2026-12-29"
    ct.mark(s, ct.load_prices()[0], "2027-01-08")            # 10 days at 3.65%/yr on $10k = $10
    assert round(s["borrow_fees"], 2) == 10.0


def test_stops_trigger_and_scorecard(setup):
    setup(AAA=100.0, SPY=500)
    ct.main(["buy", "AAA", "10000", "x"])
    assert ct.load_book()["positions"]["AAA"]["stop"] == 88.0          # default 12% below
    with pytest.raises(SystemExit, match="trigger at once"):
        ct.main(["stop", "AAA", "101"])
    ct.main(["stop", "AAA", "95"])
    setup(AAA=94.0, SPY=490)
    px, day = ct.load_prices()
    msgs = ct.run_stops(px, day)
    b = ct.load_book()
    assert len(msgs) == 1 and not b["positions"]
    t = b["trades"][-1]
    assert t["stopped"] and t["ret_pct"] == -6.0 and t["spy_ret_pct"] == -2.0
    ct.main(["lesson", "AAA", "Stopped out early; the trend never confirmed."])
    assert ct.load_book()["trades"][-1]["lesson"].startswith("Stopped")


def test_short_stop_above(setup):
    setup(death={"DDD": 50.0})
    ct.main(["--book", "short", "short", "DDD", "5000", "x", "--stop", "55"])
    assert ct.load_book("short")["positions"]["DDD"]["stop"] == 55
    setup(DDD=56.0)
    assert ct.run_stops(*ct.load_prices()) and not ct.load_book("short")["positions"]


def test_refresh_updates_quotes_stops_and_marks(setup):
    import pandas as pd
    from datetime import datetime
    from scanner import refresh
    setup(AAA=100.0, SPY=500)
    ct.main(["buy", "AAA", "10000", "x"])
    d = json.loads(ct.DATA.read_text())
    idx = pd.to_datetime(["2026-12-29", "2026-12-30"])
    closes = {"AAA": pd.Series([100.0, 87.0], idx), "SPY": pd.Series([500.0, 505.0], idx)}
    stops = refresh.refresh(d, closes, datetime(2026, 12, 30, 11, 5, tzinfo=refresh.ET))
    assert d["quotes"]["AAA"]["price"] == 87.0 and d["quotes"]["SPY"]["chg_1d_pct"] == 1.0
    assert len(stops) == 1 and not ct.load_book()["positions"]       # 87 is below the 88 stop
    assert ct.load_book()["history"][-1]["date"] == "2026-12-30"


def test_trader_brief_runs(setup):
    from scanner import trader_tools
    setup(AAA=100.0, SPY=500)
    ct.main(["buy", "AAA", "10000", "x"])
    rep = trader_tools.brief("long")
    assert rep["account"]["positions"][0]["ticker"] == "AAA"
    assert rep["regime"]["label"] in ("risk-on", "neutral", "risk-off", "washed-out")
    trader_tools._print(rep)
