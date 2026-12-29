"""Stocks removed from the S&P 500 during the price window, to limit survivorship bias.

The scan's universe is what's listed today, so a backtest on it never sees the companies that
collapsed, were taken over or got dropped along the way. Wikipedia keeps a dated table of S&P 500
changes; this fetches the removals, downloads whatever prices Yahoo still has for them, and hands
the ones that are no longer listed to the backtest. Yahoo often has nothing for delisted tickers,
so this only reduces the bias; the dashboard reports how many were found.

The last good list is saved in data/removed.json so a broken page doesn't lose it.
"""
from __future__ import annotations

import io
import json
import logging
import re
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from . import data
from .universe import _get, _us

log = logging.getLogger(__name__)

CACHE = Path(__file__).resolve().parent.parent / "data" / "removed.json"
URL = "https://en.wikipedia.org/wiki/Historical_components_of_the_S%26P_500"
YEARS = 3


def _flat(col) -> str:
    parts = col if isinstance(col, tuple) else (col,)
    return " ".join(str(p) for p in parts if not str(p).startswith("Unnamed")).strip()


def parse_changes(html: str) -> list[dict]:
    """Removals from Wikipedia's 'Selected changes to the list of S&P 500 components' table."""
    for t in pd.read_html(io.StringIO(html)):
        cols = [_flat(c) for c in t.columns]
        rem = [i for i, c in enumerate(cols) if c.startswith("Removed") and ("Ticker" in c or "Symbol" in c)]
        dcol = [i for i, c in enumerate(cols) if "Date" in c]
        if not rem or not dcol:
            continue
        name = [i for i, c in enumerate(cols) if c.startswith("Removed") and "Security" in c]
        out = []
        for _, row in t.iterrows():
            sym = str(row.iloc[rem[0]]).strip()
            when = pd.to_datetime(str(row.iloc[dcol[0]]), errors="coerce")
            if not sym or sym == "nan" or pd.isna(when) or not re.fullmatch(r"[A-Z.\-]{1,6}", sym):
                continue
            out.append({"ticker": _us(sym), "name": str(row.iloc[name[0]]) if name else "",
                        "date": when.date().isoformat()})
        if out:
            return out
    raise ValueError("no S&P 500 changes table found")


def removals() -> list[dict]:
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else []
    try:
        fresh = parse_changes(_get(URL))
        merged = {(r["ticker"], r["date"]): r for r in cache + fresh}
        cache = sorted(merged.values(), key=lambda r: r["date"], reverse=True)
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(cache, indent=0))
    except Exception as e:  # noqa: BLE001
        log.warning("S&P 500 changes unavailable (%s); using %d saved", e, len(cache))
    since = (date.today() - timedelta(days=365 * YEARS)).isoformat()
    return [r for r in cache if r["date"] >= since]


def load(listed: set[str]) -> tuple[dict[str, pd.DataFrame], dict]:
    """Prices for removed stocks that are no longer listed today, plus coverage numbers."""
    rem = removals()
    gone = sorted({r["ticker"] for r in rem} - listed)
    # 5 years: a stock that stopped trading in 2024 still needs ~200 earlier days for its 200-day average
    prices = data.history(gone, period="5y") if gone else {}
    info = {"removed_from_sp500": len({r["ticker"] for r in rem}), "no_longer_listed": len(gone),
            "with_prices": len(prices), "since": (date.today() - timedelta(days=365 * YEARS)).isoformat()}
    log.info("survivorship: %s", info)
    return prices, info
