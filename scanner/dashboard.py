"""Builds the data behind the online dashboard (docs/index.html reads docs/data.json).

Per flagged ticker: two years of price with the 50/200-day lines (for the before/after chart),
expected cross date, performance since the cross, recent news, next earnings date, sector.
Also keeps data/history.json, a running log of every ticker the scanner has flagged, and
computes how often an "approaching" signal turned into a cross over the past year.
Fundamentals, analyst and insider activity come from Yahoo per flagged ticker; the backtest,
paper portfolio and market breadth come from scanner/insights.py (docs/events.json holds the
backtest events, loaded only when that tab is opened).
"""
from __future__ import annotations

import json
import logging
import math
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from . import claude_trader, config, delisted, insights

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
HISTORY = ROOT / "data" / "history.json"
EXTRAS_CACHE = ROOT / "data" / "extras.json"  # last good sector/earnings per ticker, in case Yahoo rate-limits
WATCHLIST_FILE = ROOT / "data" / "watchlist.json"  # tickers that get email alerts (edit on GitHub)
DEATH_DETAIL = 50  # death-cross stocks that get fundamentals, news and a chart
# S&P 500 sector ETFs with each sector's approximate share of the index (box sizes on the sector map).
SECTORS = {"XLK": ("Technology", 33), "XLF": ("Financials", 13), "XLY": ("Consumer Discretionary", 10.5),
           "XLC": ("Communication Services", 10), "XLV": ("Health Care", 9.5), "XLI": ("Industrials", 8.5),
           "XLP": ("Consumer Staples", 5), "XLE": ("Energy", 3), "XLU": ("Utilities", 2.4),
           "XLRE": ("Real Estate", 2), "XLB": ("Materials", 1.8)}
CHART_DAYS = 520  # about two years of trading days (prices are downloaded for 3y so the 200-day line covers all of it)


def _num(x, nd=2):
    if x is None:
        return None
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) or math.isinf(x) else round(x, nd)


def _str(x):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) or x == "" else str(x)


def _add_business_days(d: str, n: float) -> str | None:
    if n is None or (isinstance(n, float) and math.isnan(n)):
        return None
    return str(np.busday_offset(d, max(1, int(math.ceil(n))), roll="forward"))


# ---------- per-ticker extras from Yahoo (news, earnings, sector) ----------

def _news(tk) -> list[dict]:
    out = []
    try:
        items = tk.news or []
    except Exception:  # noqa: BLE001
        return out
    for it in items[:6]:
        c = it.get("content", it)  # newer yfinance nests everything under "content"
        title = c.get("title")
        url = (c.get("canonicalUrl") or {}).get("url") or (c.get("clickThroughUrl") or {}).get("url") or c.get("link")
        pub = (c.get("provider") or {}).get("displayName") or c.get("publisher")
        when = c.get("pubDate") or c.get("displayTime")
        if not when and c.get("providerPublishTime"):
            when = datetime.utcfromtimestamp(c["providerPublishTime"]).isoformat() + "Z"
        if title and url:
            out.append({"title": title, "url": url, "publisher": pub, "time": when})
    return out[:5]


def _earnings(tk) -> str | None:
    try:
        cal = tk.calendar
        dates = cal.get("Earnings Date") if isinstance(cal, dict) else None
        if dates:
            future = sorted(d for d in dates if d >= date.today() - timedelta(days=1))
            return future[0].isoformat() if future else None
    except Exception:  # noqa: BLE001
        pass
    return None


_CRUMB_LOCK = threading.Lock()


def _reset_crumb(attempt: int) -> None:
    import time as _t
    from yfinance import data as _yd
    with _CRUMB_LOCK:
        yd = _yd.YfData()
        yd._crumb = None
        yd._cookie = None
        if attempt == 1:  # second failure: try Yahoo's other cookie method
            try:
                yd._set_cookie_strategy("csrf" if yd._cookie_strategy == "basic" else "basic")
            except Exception:  # noqa: BLE001
                pass
    _t.sleep(1.5 * (attempt + 1))


def _info(tk) -> dict:
    """Sector plus the fundamentals used by the dashboard's filters."""
    info = {}
    for attempt in range(3):
        try:
            info = tk.get_info() or {}
            break
        except Exception as e:  # noqa: BLE001
            # Yahoo sometimes rejects the session's "crumb" (HTTP 401 Invalid Crumb): get a new one and retry
            if "rumb" in str(e) or "401" in str(e):
                _reset_crumb(attempt)
                continue
            break
    if not info.get("marketCap"):
        try:  # fast_info uses a different Yahoo endpoint that doesn't need the crumb
            fi = tk.fast_info
            info.setdefault("marketCap", fi.get("marketCap") or fi.get("market_cap"))
            info.setdefault("regularMarketPrice", fi.get("lastPrice") or fi.get("last_price"))
        except Exception:  # noqa: BLE001
            pass
    if not info:
        return {}
    price = info.get("currentPrice") or info.get("regularMarketPrice")
    rate = info.get("dividendRate") or info.get("trailingAnnualDividendRate")
    eps, margin = info.get("trailingEps"), info.get("profitMargins")
    target = info.get("targetMeanPrice")
    return {
        "sector": info.get("sector") or info.get("category") or ("Index" if info.get("quoteType") == "INDEX" else None),
        "market_cap": _num(info.get("marketCap"), 0),
        "pe": _num(info.get("trailingPE"), 1),
        "forward_pe": _num(info.get("forwardPE"), 1),
        "div_yield": _num(rate / price * 100, 2) if rate and price else 0.0 if price else None,
        "profitable": None if eps is None and margin is None else bool((eps or 0) > 0 or (margin or 0) > 0),
        "analyst_rating": _str(info.get("recommendationKey")),
        "target_upside_pct": _num((target / price - 1) * 100, 1) if target and price else None,
    }


def _analysts(tk) -> dict:
    """Upgrades and downgrades in the last 30 days."""
    try:
        df = tk.upgrades_downgrades
        if df is None or df.empty:
            return {}
        idx = pd.to_datetime(df.index)
        if idx.tz is not None:
            idx = idx.tz_localize(None)
        recent = df[idx >= pd.Timestamp.now() - pd.Timedelta(days=30)]
        act = recent.get("Action", pd.Series(dtype=str)).astype(str).str.lower()
        latest = None
        ups = recent[act == "up"]
        if len(ups):
            r = ups.iloc[0]
            latest = {"firm": _str(r.get("Firm")), "to": _str(r.get("ToGrade")), "from": _str(r.get("FromGrade")),
                      "date": pd.Timestamp(ups.index[0]).date().isoformat()}
        return {"upgrades_30d": int((act == "up").sum()), "downgrades_30d": int((act == "down").sum()),
                "latest_upgrade": latest}
    except Exception:  # noqa: BLE001
        return {}


def _insiders(tk) -> dict:
    """Open-market insider purchases in the last 90 days."""
    try:
        df = tk.insider_transactions
        if df is None or df.empty:
            return {}
        when = pd.to_datetime(df.get("Start Date"), errors="coerce")
        text = (df.get("Text", pd.Series("", index=df.index)).astype(str) + " " +
                df.get("Transaction", pd.Series("", index=df.index)).astype(str)).str.lower()
        buys = df[(when >= pd.Timestamp.now() - pd.Timedelta(days=90)) & text.str.contains("purchase|buy", regex=True)]
        value = pd.to_numeric(buys.get("Value"), errors="coerce").sum() if len(buys) else 0
        return {"insider_buys_90d": int(len(buys)), "insider_buy_value": _num(value, 0)}
    except Exception:  # noqa: BLE001
        return {}


def _past_earnings(tk) -> list[str]:
    try:
        df = tk.get_earnings_dates(limit=12)
        if df is None or df.empty:
            return []
        today = pd.Timestamp.now().normalize()
        return sorted({pd.Timestamp(d).tz_localize(None).date().isoformat() if pd.Timestamp(d).tzinfo else
                       pd.Timestamp(d).date().isoformat() for d in df.index if pd.Timestamp(d).tz_localize(None) <= today})
    except Exception:  # noqa: BLE001
        return []


def _extras(ticker: str) -> dict:
    import yfinance as yf
    try:
        tk = yf.Ticker(ticker)
        out = {"news": _news(tk), "earnings": _earnings(tk), **_info(tk)}
        if not ticker.startswith("^"):
            out.update(_analysts(tk))
            out.update(_insiders(tk))
            out["past_earnings"] = _past_earnings(tk)
        return out
    except Exception:  # noqa: BLE001 - one bad ticker must not break the dashboard
        log.warning("dashboard: extras failed for %s", ticker, exc_info=True)
        return {}


# ---------- hit rate: how often "approaching" became a cross over the past year ----------

def approach_events(close: pd.Series) -> list[tuple[int, int | None]]:
    """(index where an approach began, trading days until it crossed or None) over the series."""
    close = close.dropna()
    if len(close) < config.SLOW_MA + config.TREND_DAYS + 2:
        return []
    fast = close.rolling(config.FAST_MA).mean()
    slow = close.rolling(config.SLOW_MA).mean()
    diff = (fast - slow).dropna().to_numpy()
    gap = diff / slow.dropna().to_numpy()[-len(diff):] * 100
    events, i, n, td = [], config.TREND_DAYS, len(diff), config.TREND_DAYS
    while i < n:
        approaching = diff[i] < 0 and abs(gap[i]) <= config.APPROACH_PCT and diff[i] > diff[i - td]
        if approaching:
            crossed = None
            for j in range(i + 1, n):
                if diff[j] > 0:
                    crossed = j - i
                    break
                if abs(gap[j]) > config.APPROACH_PCT * 2:  # drifted well away: the signal failed
                    break
            events.append((i, crossed))
            # skip to the end of this episode
            j = i + 1
            while j < n and diff[j] < 0 and abs(gap[j]) <= config.APPROACH_PCT * 2:
                j += 1
            i = j + 1
        else:
            i += 1
    return events


def hit_rate(prices: dict[str, pd.DataFrame], tickers: list[str]) -> dict:
    total = crossed10 = crossed20 = crossed_any = 0
    days = []
    for t in tickers:
        df = prices.get(t)
        if df is None:
            continue
        evs = approach_events(df["Close"])
        n = len(df["Close"].dropna()) - config.SLOW_MA + 1
        for start, d in evs:
            if n - start < 20 or n - start > 260:  # too recent to judge, or older than a year
                continue
            total += 1
            if d is not None:
                crossed_any += 1
                days.append(d)
                crossed10 += d <= 10
                crossed20 += d <= 20
    if not total:
        return {"signals": 0}
    return {
        "signals": total,
        "crossed_pct": round(crossed_any / total * 100, 1),
        "within_10_pct": round(crossed10 / total * 100, 1),
        "within_20_pct": round(crossed20 / total * 100, 1),
        "median_days": float(np.median(days)) if days else None,
    }


# ---------- tracker: running history of every flagged ticker ----------

def update_history(results: pd.DataFrame, prices: dict[str, pd.DataFrame], run_date: str) -> dict:
    hist = json.loads(HISTORY.read_text()) if HISTORY.exists() else {}
    flagged = results[results.status.isin(["crossed", "approaching"])]
    for _, r in flagged.iterrows():
        h = hist.setdefault(r.ticker, {"ticker": r.ticker, "first_flagged": run_date})
        h.update(name=_str(r.name_), indexes=_str(r.indexes), last_seen=run_date, last_status=r.status)
        if r.status == "approaching" and not h.get("first_approaching"):
            h["first_approaching"] = run_date
        if r.status == "crossed":
            h["crossed_on"] = _str(r.cross_date)
            df = prices.get(r.ticker)
            if df is not None:
                close = df["Close"].dropna()
                at = close.loc[close.index >= pd.Timestamp(r.cross_date)]
                if len(at):
                    h["cross_price"] = _num(at.iloc[0])
    # Refresh every tracked ticker with today's price and where it stands now.
    for t, h in hist.items():
        df = prices.get(t)
        if df is None:
            continue
        close = df["Close"].dropna()
        if len(close) < config.SLOW_MA:
            continue
        f = close.rolling(config.FAST_MA).mean().iloc[-1]
        s = close.rolling(config.SLOW_MA).mean().iloc[-1]
        h["price"] = _num(close.iloc[-1])
        h["gap_pct"] = _num((f - s) / s * 100)
        if h.get("cross_price"):
            h["perf_since_cross_pct"] = _num((close.iloc[-1] / h["cross_price"] - 1) * 100)
        if h.get("last_seen") != run_date:
            if h.get("crossed_on"):
                h["state"] = "still above" if f > s else "crossed back below"
            else:
                h["state"] = "faded" if f < s else "crossed (after leaving the list)"
        else:
            h["state"] = "crossed" if h.get("last_status") == "crossed" else "approaching"
        if h.get("first_approaching") and h.get("crossed_on") and h["crossed_on"] >= h["first_approaching"]:
            h["days_to_cross"] = int(np.busday_count(h["first_approaching"], h["crossed_on"]))
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    HISTORY.write_text(json.dumps(hist, indent=0, sort_keys=True, allow_nan=False, default=str))
    return hist


# ---------- the dashboard data file ----------

def series_for(df: pd.DataFrame) -> dict:
    close = df["Close"].dropna()
    f = close.rolling(config.FAST_MA).mean()
    s = close.rolling(config.SLOW_MA).mean()
    tail = close.index[-CHART_DAYS:]
    return {
        "d": [d.date().isoformat() for d in tail],
        "c": [_num(v) for v in close.loc[tail]],
        "f": [_num(v) for v in f.loc[tail]],
        "s": [_num(v) for v in s.loc[tail]],
        **{k: [_num(v) for v in df[col].reindex(tail)] for k, col in (("o", "Open"), ("h", "High"), ("l", "Low")) if col in df},
        **({"v": [None if pd.isna(v) else int(v) for v in df["Volume"].reindex(tail)]} if "Volume" in df else {}),
    }


def sectors(prices: dict[str, pd.DataFrame]) -> list[dict]:
    """Trend of each S&P 500 sector ETF, for the sector map."""
    spy = prices.get("SPY")
    spy_c = spy["Close"].dropna() if spy is not None else None
    out = []
    for t, (name, weight) in SECTORS.items():
        df = prices.get(t)
        if df is None:
            continue
        c = df["Close"].dropna()
        if len(c) < config.SLOW_MA + 5:
            continue
        f, s_ = c.rolling(config.FAST_MA).mean().iloc[-1], c.rolling(config.SLOW_MA).mean().iloc[-1]
        r = lambda n, x=c: (x.iloc[-1] / x.iloc[-1 - n] - 1) * 100 if len(x) > n else None
        out.append({"ticker": t, "name": name, "weight": weight, "price": _num(c.iloc[-1]),
                    "ret_1m": _num(r(21), 1), "ret_3m": _num(r(63), 1),
                    "vs_spy_3m": _num(r(63) - r(63, spy_c), 1) if spy_c is not None and r(63) is not None else None,
                    "gap_pct": _num((f - s_) / s_ * 100), "above200": bool(c.iloc[-1] > s_)})
    return out


def all_tickers(results: pd.DataFrame, death_rows: list[dict]) -> dict:
    """Compact status of every scanned ticker, for the watchlist: [name, price, 50-vs-200 gap %, status]."""
    death = {d["ticker"]: ("D" if d["status"] == "crossed" else "d") for d in death_rows}
    out = {}
    for r in results.itertuples():
        st = {"crossed": "G", "approaching": "A"}.get(r.status) or death.get(r.ticker) or ("+" if (r.gap_pct or 0) > 0 else "-")
        out[r.ticker] = [str(r.name_ or "")[:28], _num(r.price), _num(r.gap_pct), st]
    return out


def load_watchlist() -> list[str]:
    try:
        return [str(t).upper() for t in json.loads(WATCHLIST_FILE.read_text())]
    except (OSError, ValueError):
        return []


def quotes(prices: dict[str, pd.DataFrame]) -> dict:
    """Latest price and MA state for Claude's held tickers (both books) and the index ETFs (see claude_trader.py)."""
    want = {t for t in config.WATCHLIST if not t.startswith("^")}
    for book in (DOCS / "claude_portfolio.json", DOCS / "claude_short_portfolio.json"):
        if book.exists():
            try:
                want |= set(json.loads(book.read_text()).get("positions", {}))
            except ValueError:
                log.warning("dashboard: couldn't read %s", book)
    out = {}
    for t in sorted(want):
        df = prices.get(t)
        if df is None:
            continue
        close = df["Close"].dropna()
        if close.empty:
            continue
        f = close.rolling(config.FAST_MA).mean().iloc[-1]
        s = close.rolling(config.SLOW_MA).mean().iloc[-1]
        out[t] = {"price": _num(close.iloc[-1]), "date": close.index[-1].date().isoformat(),
                  "fast_ma": _num(f), "slow_ma": _num(s), "gap_pct": _num((f - s) / s * 100) if s else None,
                  "chg_1d_pct": _num((close.iloc[-1] / close.iloc[-2] - 1) * 100) if len(close) > 1 else None}
    return out


def build(results: pd.DataFrame, prices: dict[str, pd.DataFrame], stats: dict, warnings: list[str],
          slot: str, run_time: str) -> Path:
    flagged = results[results.status.isin(["crossed", "approaching"])].copy()
    run_date = max(results["date"]) if len(results) else date.today().isoformat()

    log.info("dashboard: fetching news/earnings/sector for %d tickers", len(flagged))
    with ThreadPoolExecutor(max_workers=4) as ex:
        extras = dict(zip(flagged.ticker, ex.map(_extras, flagged.ticker)))
    cache = json.loads(EXTRAS_CACHE.read_text()) if EXTRAS_CACHE.exists() else {}
    today = date.today().isoformat()
    for t, e in extras.items():
        old = cache.get(t, {})
        for k in ("sector", "earnings"):
            if e.get(k):
                old[k] = e[k]
            elif old.get(k) and not (k == "earnings" and old[k] < today):
                e[k] = old[k]
        cache[t] = old
    EXTRAS_CACHE.write_text(json.dumps(cache, sort_keys=True, indent=0))

    rows = []
    for _, r in flagged.iterrows():
        df = prices.get(r.ticker)
        series = None
        perf = from_high = None
        if df is not None:
            close = df["Close"].dropna()
            f = close.rolling(config.FAST_MA).mean()
            s = close.rolling(config.SLOW_MA).mean()
            tail = close.index[-CHART_DAYS:]
            series = {
                "d": [d.date().isoformat() for d in tail],
                "c": [_num(v) for v in close.loc[tail]],
                "f": [_num(v) for v in f.loc[tail]],
                "s": [_num(v) for v in s.loc[tail]],
                **{k: [_num(v) for v in df[col].reindex(tail)] for k, col in (("o", "Open"), ("h", "High"), ("l", "Low")) if col in df},
                **({"v": [None if pd.isna(v) else int(v) for v in df["Volume"].reindex(tail)]} if "Volume" in df else {}),
            }
            hi52 = (df["High"] if "High" in df else close).dropna().iloc[-252:].max()
            from_high = _num((close.iloc[-1] / hi52 - 1) * 100, 1) if hi52 else None
            if r.status == "crossed" and _str(r.cross_date):
                at = close.loc[close.index >= pd.Timestamp(r.cross_date)]
                if len(at):
                    perf = _num((close.iloc[-1] / at.iloc[0] - 1) * 100)
        ex = extras.get(r.ticker, {})
        earn = ex.get("earnings")
        rows.append({
            "ticker": r.ticker, "name": r.name_, "indexes": r.indexes, "is_index": bool(r.is_watchlist),
            "status": r.status, "price": _num(r.price), "fast_ma": _num(r.fast_ma), "slow_ma": _num(r.slow_ma),
            "gap_pct": _num(r.gap_pct, 3), "gap_change_pct": _num(r.gap_change_pct, 3),
            "avg_volume": _num(r.avg_volume, 0), "date": r.date,
            "cross_date": _str(r.cross_date),
            "days_since_cross": None if pd.isna(r.days_since_cross) else int(r.days_since_cross),
            "est_days_to_cross": _num(r.est_days_to_cross, 1),
            "expected_cross_date": _add_business_days(run_date, r.est_days_to_cross) if r.status == "approaching" else None,
            "perf_since_cross_pct": perf,
            "sector": ex.get("sector"), "earnings": earn,
            "earnings_soon": bool(earn and earn <= (date.today() + timedelta(days=14)).isoformat()),
            "news": ex.get("news", []),
            "tags": list(r.tags) if isinstance(r.get("tags"), (list, tuple)) else [],
            "slope50_10d": _num(r.get("slope50_10d")), "px_vs_200": _num(r.get("px_vs_200")),
            "depth_below": _num(r.get("depth_below")), "off_52w_high": _num(r.get("off_52w_high")),
            "rs_3m": _num(r.get("rs_3m"), 1), "best_setup": bool(r.get("best_setup") is True),
            "from_high_pct": from_high,
            "market_cap": ex.get("market_cap"), "pe": ex.get("pe"), "forward_pe": ex.get("forward_pe"),
            "div_yield": ex.get("div_yield"), "profitable": ex.get("profitable"),
            "analyst_rating": ex.get("analyst_rating"), "target_upside_pct": ex.get("target_upside_pct"),
            "upgrades_30d": ex.get("upgrades_30d"), "downgrades_30d": ex.get("downgrades_30d"),
            "latest_upgrade": ex.get("latest_upgrade"),
            "insider_buys_90d": ex.get("insider_buys_90d"), "insider_buy_value": ex.get("insider_buy_value"),
            "past_earnings": ex.get("past_earnings", []),
            "series": series,
        })

    hist = update_history(results, prices, run_date)
    universe = [t for t in results.ticker]
    hr = hit_rate(prices, universe)
    try:
        try:
            gone, surv = delisted.load(set(prices) | set(universe))
        except Exception:  # noqa: BLE001
            log.exception("dashboard: removed-stock prices unavailable")
            gone, surv = {}, {}
        extra, events = insights.build({**prices, **gone}, universe + sorted(gone), score_for=set(flagged.ticker),
                                       removed=set(gone))
        extra["survivorship"] = {**surv, **extra.get("survivorship", {})}
        scores = extra.pop("_scores", {})
        for row in rows:
            sc = scores.get(row["ticker"], {}).get(row["status"])
            row["score"] = sc and sc["score"]
            row["score_detail"] = sc
        names = dict(zip(results.ticker, results.name_))
        idx = dict(zip(results.ticker, results.indexes))
        for dr in extra.get("death_rows", []):
            dr["name"], dr["indexes"] = names.get(dr["ticker"]), idx.get(dr["ticker"])
    except Exception:  # noqa: BLE001 - the rest of the dashboard still works without these
        log.exception("dashboard: backtest/portfolio/breadth failed")
        extra, events = {}, {}

    # Stop-losses for both NZ accounts, on this scan's prices.
    stops = []
    try:
        last = {t: float(df["Close"].dropna().iloc[-1]) for t, df in prices.items() if len(df["Close"].dropna())}
        stops = claude_trader.run_stops(last, run_date)
        claude_trader.mark_books(last, run_date)
        for m in stops:
            log.info("stop: %s", m)
    except Exception:  # noqa: BLE001
        log.exception("dashboard: stop check failed")

    # Fundamentals, news and a chart for the freshest death crosses, like the golden-cross lists get.
    drs = extra.get("death_rows", [])
    pick = sorted(drs, key=lambda d: (d["status"] != "crossed", d.get("days_since_cross") or 0,
                                      d.get("est_days_to_cross") or 99))[:DEATH_DETAIL]
    with ThreadPoolExecutor(max_workers=4) as ex:
        dextras = dict(zip([d["ticker"] for d in pick], ex.map(_extras, [d["ticker"] for d in pick])))
    for d in pick:
        e = dextras.get(d["ticker"]) or {}
        earn = e.get("earnings") or cache.get(d["ticker"], {}).get("earnings")
        d.update({k: e.get(k) for k in ("sector", "news", "market_cap", "pe", "forward_pe", "div_yield", "profitable",
                                        "analyst_rating", "target_upside_pct", "upgrades_30d", "downgrades_30d",
                                        "latest_upgrade", "insider_buys_90d", "insider_buy_value", "past_earnings")})
        d["earnings"] = earn if earn and earn >= today else None
        d["earnings_soon"] = bool(d["earnings"] and d["earnings"] <= (date.today() + timedelta(days=14)).isoformat())
        df = prices.get(d["ticker"])
        if df is not None:
            d["series"] = series_for(df)

    payload = {
        "generated": run_time, "slot": slot, "data_date": run_date, "stats": stats, "warnings": warnings,
        "settings": {"fast": config.FAST_MA, "slow": config.SLOW_MA, "approach_pct": config.APPROACH_PCT,
                     "recent_days": config.RECENT_DAYS, "trend_days": config.TREND_DAYS},
        "hit_rate": hr, "rows": rows, **extra, "quotes": quotes(prices),
        "stops_today": stops, "sectors": sectors(prices), "watchlist_file": load_watchlist(),
        "all": all_tickers(results, drs),
        "tracker": sorted(hist.values(), key=lambda h: h.get("last_seen", ""), reverse=True),
    }
    DOCS.mkdir(exist_ok=True)
    out = DOCS / "data.json"
    out.write_text(json.dumps(payload, separators=(",", ":"), allow_nan=False, default=str))
    if events:
        ev = DOCS / "events.json"
        ev.write_text(json.dumps(events, separators=(",", ":"), allow_nan=False))
        log.info("dashboard: wrote %s (%d KB, %d events)", ev, ev.stat().st_size // 1024, len(events["events"]))
    log.info("dashboard: wrote %s (%d KB)", out, out.stat().st_size // 1024)
    return out
