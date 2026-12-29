"""History-based extras for the dashboard: backtest events, a paper portfolio and market breadth.

Everything here runs on the prices the scan already downloaded (about 3 years per ticker), so it
costs no extra requests to Yahoo. The universe is today's index members, so results carry
survivorship bias (stocks that were delisted along the way are missing); the dashboard says so.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import config

HORIZONS = [10, 20, 60, 120, 250]   # trading days: 2 weeks, 1 month, 3 months, 6 months, 1 year
APPROACH_LEVELS = [0.5, 1.0, 2.0]   # % gaps for the "buy while approaching" backtest entries
DISPLAY_DAYS = 520                  # about two years: breadth chart and paper portfolio span

# Paper portfolio rules (also shown on the dashboard).
PORTFOLIO = {
    "start_cash": 10_000.0,
    "position_pct": 5.0,        # each buy is 5% of the portfolio's value at the time
    "max_hold_days": 60,        # sell after about 3 months...
    "min_price": 5.0,           # ...or sooner if the 50-day falls back below the 200-day
    "min_avg_volume": 500_000,
}


def _r(x, nd=1):
    if x is None:
        return None
    x = float(x)
    return None if math.isnan(x) or math.isinf(x) else round(x, nd)


def benchmark(prices: dict[str, pd.DataFrame]) -> pd.Series | None:
    for t in ("SPY", "^GSPC"):
        df = prices.get(t)
        if df is not None and len(df["Close"].dropna()) > config.SLOW_MA:
            return df["Close"].dropna()
    return None


def _prep(df: pd.DataFrame):
    close = df["Close"].dropna()
    if len(close) < config.SLOW_MA + config.TREND_DAYS + 2:
        return None
    fast = close.rolling(config.FAST_MA).mean()
    slow = close.rolling(config.SLOW_MA).mean()
    vol = df["Volume"].reindex(close.index) if "Volume" in df else pd.Series(np.nan, index=close.index)
    high = df["High"].reindex(close.index) if "High" in df else close
    return {
        "close": close,
        "c": close.to_numpy(dtype=float),
        "diff": (fast - slow).to_numpy(dtype=float),
        "slow": slow.to_numpy(dtype=float),
        "vol20": vol.rolling(20, min_periods=5).mean().to_numpy(dtype=float),
        "hi52": high.rolling(252, min_periods=120).max().to_numpy(dtype=float),
    }


def cross_indexes(diff: np.ndarray) -> np.ndarray:
    """Bar indexes where the fast MA moved from at/below the slow MA to above it."""
    prev, cur = diff[:-1], diff[1:]
    ok = ~np.isnan(prev) & ~np.isnan(cur)
    return np.nonzero(ok & (prev <= 0) & (cur > 0))[0] + 1


def approach_starts(diff: np.ndarray, slow: np.ndarray, pct: float) -> list[int]:
    """Bar indexes where an "approaching" episode began at the given gap, same rule as the scanner."""
    td = config.TREND_DAYS
    gap = np.abs(diff / slow * 100)
    out, i, n = [], td, len(diff)
    while i < n:
        d, dp = diff[i], diff[i - td]
        if not (np.isnan(d) or np.isnan(dp)) and d < 0 and gap[i] <= pct and d > dp:
            out.append(i)
            j = i + 1  # skip to the end of this episode
            while j < n and diff[j] < 0 and gap[j] <= pct * 2:
                j += 1
            i = j + 1
        else:
            i += 1
    return out


def death_exit(diff: np.ndarray, i: int, cap: int | None = None) -> tuple[int, bool]:
    """(exit bar, still open) for a position bought at bar i: first close with the fast MA back below."""
    end = len(diff) - 1 if cap is None else min(len(diff) - 1, i + cap)
    below = np.nonzero(diff[i + 1:end + 1] < 0)[0]
    if len(below):
        return i + 1 + int(below[0]), False
    return end, cap is None or i + cap > len(diff) - 1


def build(prices: dict[str, pd.DataFrame], tickers: list[str]) -> tuple[dict, dict]:
    """Returns (summary for data.json, backtest events for events.json)."""
    bench = benchmark(prices)
    if bench is None:
        return {}, {}
    ref = bench.index
    ref_pos = pd.Index(ref)
    spy_up = (bench > bench.rolling(config.SLOW_MA).mean()).to_numpy()
    disp = ref[-DISPLAY_DAYS:]
    above = np.zeros(len(disp)); golden = np.zeros(len(disp)); counted = np.zeros(len(disp))
    cross_count = np.zeros(len(ref))

    names, events, trades = [], [], []
    for t in tickers:
        df = prices.get(t)
        if df is None or t in config.WATCHLIST:
            continue
        p = _prep(df)
        if p is None:
            continue
        close, c, diff, slow = p["close"], p["c"], p["diff"], p["slow"]

        # Breadth: is the stock above its 200-day, and is its 50-day above the 200-day?
        s200 = pd.Series(slow, index=close.index)
        valid = s200.notna()
        a = (close > s200).where(valid).reindex(disp, method="ffill", limit=3)
        g = (pd.Series(diff, index=close.index) > 0).where(valid).reindex(disp, method="ffill", limit=3)
        m = a.notna().to_numpy()
        above[m] += a[m].astype(float).to_numpy(); golden[m] += g[m].astype(float).to_numpy(); counted[m] += 1

        def ev(i: int, kind: int, exit_info=None):
            if c[i] < config.MIN_PRICE or not (p["vol20"][i] >= config.MIN_AVG_VOLUME):
                return None
            di = int(ref_pos.searchsorted(close.index[i], side="right")) - 1
            if di < 0:
                return None
            fwd = [_r((c[i + h] / c[i] - 1) * 100) if i + h < len(c) else None for h in HORIZONS]
            hi = p["hi52"][i]
            row = [len(names), di, kind, _r(c[i], 2), int(p["vol20"][i]),
                   _r((c[i] / hi - 1) * 100) if hi and not np.isnan(hi) else None,
                   int(bool(spy_up[di])), *fwd]
            if exit_info:
                j, still_open = exit_info
                row += [_r((c[j] / c[i] - 1) * 100), j - i, int(still_open)]
            else:
                row += [None, None, None]
            return row

        added = []
        for i in cross_indexes(diff):
            row = ev(int(i), 0, death_exit(diff, int(i)))
            if row:
                added.append(row)
                cross_count[row[1]] += 1
            # Paper portfolio candidate (stricter liquidity rules, capped hold).
            if c[i] >= PORTFOLIO["min_price"] and p["vol20"][i] >= PORTFOLIO["min_avg_volume"]:
                j, still_open = death_exit(diff, int(i), PORTFOLIO["max_hold_days"])
                trades.append({"ticker": t, "buy_date": close.index[i], "buy": float(c[i]),
                               "sell_date": close.index[j], "sell": float(c[j]), "open": still_open,
                               "reason": "still held" if still_open else (
                                   "50-day fell below 200-day" if diff[j] < 0 else f"{PORTFOLIO['max_hold_days']} days up"),
                               "dollar_vol": float(c[i] * p["vol20"][i]), "close": close})
        for k, pct in enumerate(APPROACH_LEVELS, start=1):
            for i in approach_starts(diff, slow, pct):
                row = ev(i, k)
                if row:
                    added.append(row)
        if added:
            names.append(t)
            events.extend(added)

    breadth = {
        "d": [d.date().isoformat() for d in disp],
        "above200": [_r(a / n * 100) if n else None for a, n in zip(above, counted)],
        "golden": [_r(g / n * 100) if n else None for g, n in zip(golden, counted)],
        "crosses": [int(x) for x in cross_count[-len(disp):]],
    }
    bench_disp = bench.reindex(disp)
    summary = {
        "breadth": breadth,
        "spy": {"d": breadth["d"], "c": [_r(v, 2) for v in bench_disp]},
        "spy_above200": bool(spy_up[-1]),
        "portfolio": simulate(trades, bench, disp),
    }
    events_payload = {
        "fields": ["t", "di", "kind", "price", "avg_vol", "from_high_pct", "spy_up",
                   *[f"r{h}" for h in HORIZONS], "r_exit", "exit_days", "open"],
        "horizons": HORIZONS, "approach_levels": APPROACH_LEVELS,
        "tickers": names, "dates": [d.date().isoformat() for d in ref], "spy": [_r(v, 2) for v in bench],
        "events": events,
    }
    return summary, events_payload


def simulate(trades: list[dict], bench: pd.Series, days: pd.DatetimeIndex) -> dict:
    """Day-by-day paper portfolio over `days` following PORTFOLIO's rules."""
    P = PORTFOLIO
    start = days[0]
    todo = sorted((t for t in trades if t["buy_date"] >= start), key=lambda t: (t["buy_date"], -t["dollar_vol"]))
    by_day: dict = {}
    for t in todo:
        by_day.setdefault(t["buy_date"].normalize(), []).append(t)
    cash, held, done, curve = P["start_cash"], [], [], []
    marks: dict[str, pd.Series] = {}

    def mark(t, d):
        s = marks.get(t["ticker"])
        if s is None:
            s = marks[t["ticker"]] = t["close"]
        v = s.asof(d)
        return t["buy"] if v is None or (isinstance(v, float) and math.isnan(v)) else float(v)

    for d in days:
        dn = d.normalize()
        for t in [h for h in held if not h["open"] and h["sell_date"].normalize() <= dn]:
            cash += t["shares"] * t["sell"]
            held.remove(t)
            done.append(t)
        equity = cash + sum(h["shares"] * mark(h, d) for h in held)
        for t in by_day.get(dn, []):
            size = equity * P["position_pct"] / 100
            if cash >= size and not any(h["ticker"] == t["ticker"] for h in held):
                t = dict(t, shares=size / t["buy"], cost=size)
                cash -= size
                held.append(t)
        curve.append(cash + sum(h["shares"] * mark(h, d) for h in held))

    curve = np.array(curve)
    b = bench.reindex(days, method="ffill").to_numpy(dtype=float)
    bench_curve = P["start_cash"] * b / b[0] if len(b) and b[0] else np.full(len(days), np.nan)
    peak = np.maximum.accumulate(curve)
    closed_rets = [(t["sell"] / t["buy"] - 1) * 100 for t in done]

    def fmt(t, still):
        last = mark(t, days[-1]) if still else t["sell"]
        return {"ticker": t["ticker"], "buy_date": t["buy_date"].date().isoformat(), "buy": _r(t["buy"], 2),
                "sell_date": None if still else t["sell_date"].date().isoformat(), "sell": _r(last, 2),
                "ret_pct": _r((last / t["buy"] - 1) * 100), "pnl": _r(t["shares"] * (last - t["buy"]), 0),
                "reason": "still held" if still else t["reason"]}

    return {
        "rules": P,
        "start": days[0].date().isoformat(),
        "d": [d.date().isoformat() for d in days],
        "value": [_r(v, 0) for v in curve],
        "bench": [_r(v, 0) for v in bench_curve],
        "final": _r(curve[-1], 0),
        "return_pct": _r((curve[-1] / P["start_cash"] - 1) * 100),
        "bench_return_pct": _r((bench_curve[-1] / P["start_cash"] - 1) * 100),
        "max_drawdown_pct": _r(((curve - peak) / peak).min() * 100),
        "trades": len(done) + len(held),
        "win_rate_pct": _r(sum(r > 0 for r in closed_rets) / len(closed_rets) * 100) if closed_rets else None,
        "avg_trade_pct": _r(np.mean(closed_rets)) if closed_rets else None,
        "cash": _r(cash, 0),
        "open": [fmt(t, True) for t in sorted(held, key=lambda t: t["buy_date"], reverse=True)],
        "closed": [fmt(t, False) for t in sorted(done, key=lambda t: t["sell_date"], reverse=True)],
    }
