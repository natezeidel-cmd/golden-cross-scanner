import sys
import types

import pandas as pd

from scanner import dashboard


class FakeTicker:
    def __init__(self, t):
        self.news = [{"content": {"title": "Big news", "canonicalUrl": {"url": "https://example.com"}, "provider": {"displayName": "Wire"},
                                  "pubDate": "2026-12-20T10:00:00Z"}}]
        self.calendar = {"Earnings Date": [pd.Timestamp.now().date() + pd.Timedelta(days=20)]}
        now = pd.Timestamp.now()
        self.upgrades_downgrades = pd.DataFrame({"Firm": ["GS", "MS", "JPM"], "ToGrade": ["Buy", "Hold", "Buy"], "FromGrade": ["Neutral", "Buy", "Hold"],
                                                 "Action": ["up", "down", "up"]}, index=pd.DatetimeIndex([now - pd.Timedelta(days=2), now - pd.Timedelta(days=5), now - pd.Timedelta(days=90)], name="GradeDate"))
        self.insider_transactions = pd.DataFrame({"Start Date": [now - pd.Timedelta(days=10), now - pd.Timedelta(days=20)],
                                                  "Text": ["Purchase at price 10.00 per share.", "Sale at price 12.00 per share."],
                                                  "Transaction": ["", ""], "Value": [50000, 90000]})

    def get_info(self):
        return {"sector": "Technology", "marketCap": 5e10, "trailingPE": 22.5, "currentPrice": 100.0, "dividendRate": 1.5,
                "trailingEps": 4.2, "recommendationKey": "buy", "targetMeanPrice": 120.0}

    def get_earnings_dates(self, limit=12):
        idx = pd.DatetimeIndex([pd.Timestamp("2027-02-01"), pd.Timestamp("2026-10-28"), pd.Timestamp("2026-07-29")]).tz_localize("America/New_York")
        return pd.DataFrame({"EPS Estimate": [1, 1, 1]}, index=idx)


def test_extras_with_fake_yahoo(monkeypatch):
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=FakeTicker))
    e = dashboard._extras("AAA")
    assert e["sector"] == "Technology" and e["market_cap"] == 5e10 and e["div_yield"] == 1.5 and e["profitable"] is True
    assert e["upgrades_30d"] == 1 and e["downgrades_30d"] == 1 and e["latest_upgrade"]["firm"] == "GS"
    assert e["insider_buys_90d"] == 1 and e["insider_buy_value"] == 50000
    assert "2026-10-28" in e["past_earnings"] and all(d <= pd.Timestamp.now().date().isoformat() for d in e["past_earnings"])
    assert e["target_upside_pct"] == 20.0 and e["news"][0]["title"] == "Big news"


def test_extras_never_raises(monkeypatch):
    def boom(t):
        raise RuntimeError("rate limited")
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=boom))
    assert dashboard._extras("AAA") == {}
