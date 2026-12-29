"""Quick price refresh between full scans (every 30 minutes while the market is open).

The full scan downloads every listed stock and takes several minutes, so it runs three times a
day. This refresh only fetches the tickers whose numbers people watch closely: everything the two
NZ accounts hold, the index and sector ETFs, and the watchlist. It updates those prices in
docs/data.json ("quotes"), checks the stop-losses, records both accounts' value, and the workflow
republishes the dashboard.

    FORCE=1 python -m scanner.refresh     # run outside market hours too
"""
from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

from . import claude_trader, config

log = logging.getLogger(__name__)
ET = ZoneInfo("America/New_York")
DATA = Path(__file__).resolve().parent.parent / "docs" / "data.json"


def market_open(now: datetime) -> bool:
    if now.weekday() >= 5 or not (time(9, 30) <= now.time() <= time(16, 10)):
        return False
    from .main import is_trading_day
    return is_trading_day(now)


def want(d: dict) -> list[str]:
    t = set(d.get("quotes", {})) | {"SPY"} | set(d.get("watchlist_file", []))
    for kind in ("long", "short"):
        if claude_trader.book_path(kind).exists():
            t |= set(claude_trader.load_book(kind)["positions"])
    return sorted(x for x in t if not x.startswith("^"))


def fetch(tickers: list[str]) -> dict[str, pd.Series]:
    df = yf.download(tickers, period="10d", interval="1d", group_by="ticker", auto_adjust=False,
                     threads=True, progress=False)
    out = {}
    for t in tickers:
        try:
            s = (df[t] if isinstance(df.columns, pd.MultiIndex) else df)["Close"].dropna()
        except KeyError:
            continue
        if len(s):
            out[t] = s
    return out


def refresh(d: dict, closes: dict[str, pd.Series], now: datetime) -> list[str]:
    q = d.setdefault("quotes", {})
    for t, s in closes.items():
        e = q.setdefault(t, {})
        e["price"] = round(float(s.iloc[-1]), 2)
        e["date"] = s.index[-1].date().isoformat()
        if len(s) > 1:
            e["chg_1d_pct"] = round((float(s.iloc[-1]) / float(s.iloc[-2]) - 1) * 100, 2)
    d["quotes_time"] = now.strftime("%a %b %d, %I:%M %p ET")
    day = now.date().isoformat()
    px = {t: e["price"] for t, e in q.items() if e.get("price")}
    stops = claude_trader.run_stops(px, day)
    if stops:
        d["stops_today"] = (d.get("stops_today") or []) + stops
    claude_trader.mark_books(px, day)
    return stops


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    now = datetime.now(ET)
    if os.environ.get("FORCE") != "1" and not market_open(now):
        log.info("market closed; nothing to refresh")
        return 0
    d = json.loads(DATA.read_text())
    tickers = want(d)
    closes = fetch(tickers)
    if len(closes) < len(tickers) / 2:
        log.warning("only %d of %d prices came back; leaving the data as it was", len(closes), len(tickers))
        return 0
    stops = refresh(d, closes, now)
    DATA.write_text(json.dumps(d, separators=(",", ":"), allow_nan=False, default=str))
    log.info("refreshed %d prices; %d stops", len(closes), len(stops))
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            f.write("updated=1\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
