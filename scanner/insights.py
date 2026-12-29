"""History-based extras for the dashboard: backtest events, a paper portfolio and market breadth.

Everything here runs on the prices the scan already downloaded (about 3 years per ticker), so it
costs no extra requests to Yahoo. To limit survivorship bias, stocks removed from the S&P 500
during the period are added back where Yahoo still has their prices (see delisted.py); a stock
whose prices stop is treated as sold at its last price.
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
        "vol100": vol.rolling(100, min_periods=40).mean().to_numpy(dtype=float),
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


def death_exit(diff: np.ndarray, i: int, cap: int | None = None, up: bool = False) -> tuple[int, bool]:
    """(exit bar, still open) for a position opened at bar i.

    Long after a golden cross (up=False): exit at the first close with the fast MA back below.
    Short after a death cross (up=True): exit at the first close with the fast MA back above.
    """
    end = len(diff) - 1 if cap is None else min(len(diff) - 1, i + cap)
    seg = diff[i + 1:end + 1]
    hit = np.nonzero(seg > 0 if up else seg < 0)[0]
    if len(hit):
        return i + 1 + int(hit[0]), False
    return end, cap is None or i + cap > len(diff) - 1


def death_indexes(diff: np.ndarray) -> np.ndarray:
    """Bar indexes where the fast MA moved from above the slow MA to at/below it."""
    prev, cur = diff[:-1], diff[1:]
    ok = ~np.isnan(prev) & ~np.isnan(cur)
    return np.nonzero(ok & (prev > 0) & (cur <= 0))[0] + 1


KIND_DEATH = len(APPROACH_LEVELS) + 1  # event kinds: 0 golden cross, 1..3 approaching, 4 death cross

# Factors for the "what works" table and the strength score. Bucket rule: lo <= value < hi.
FACTORS = [
    {"key": "from_high_pct", "label": "Distance from 52-week high",
     "buckets": [["Within 5%", -5, None], ["5–15% below", -15, -5], ["15–30% below", -30, -15], ["Over 30% below", None, -30]]},
    {"key": "slope200", "label": "200-day average over the past month",
     "buckets": [["Rising", 0.5, None], ["Flat", -0.5, 0.5], ["Falling", None, -0.5]]},
    {"key": "mom60", "label": "Return over the prior 3 months",
     "buckets": [["Up over 20%", 20, None], ["Up 0–20%", 0, 20], ["Down 0–20%", -20, 0], ["Down over 20%", None, -20]]},
    {"key": "vol_surge", "label": "Volume vs its 100-day average",
     "buckets": [["Over 1.5×", 1.5, None], ["1–1.5×", 1, 1.5], ["Under 1×", None, 1]]},
    {"key": "dollar_vol", "label": "Dollars traded per day",
     "buckets": [["Over $100M", 1e8, None], ["$10M–100M", 1e7, 1e8], ["Under $10M", None, 1e7]]},
    {"key": "price", "label": "Share price",
     "buckets": [["Over $50", 50, None], ["$10–50", 10, 50], ["Under $10", None, 10]]},
    {"key": "spy_up", "label": "S&P 500 trend",
     "buckets": [["Above its 200-day", 0.5, None], ["Below its 200-day", None, 0.5]]},
    {"key": "breadth", "label": "Stocks above their 200-day",
     "buckets": [["Over 60%", 60, None], ["40–60%", 40, 60], ["Under 40%", None, 40]]},
]
SCORE_HORIZON = 60   # the strength score is trained on 3-month returns vs SPY
SCORE_SHRINK = 200   # buckets with few signals count for less


def bucket(f: dict, v) -> int | None:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    for k, (_, lo, hi) in enumerate(f["buckets"]):
        if (lo is None or v >= lo) and (hi is None or v < hi):
            return k
    return None


def _factors_at(p: dict, i: int, spy_up: bool, breadth) -> dict:
    c, hi, slow, v20, v100 = p["c"], p["hi52"][i], p["slow"], p["vol20"][i], p["vol100"][i]
    return {
        "from_high_pct": _r((c[i] / hi - 1) * 100) if hi and not np.isnan(hi) else None,
        "slope200": _r((slow[i] / slow[i - 20] - 1) * 100, 2) if i >= 20 and slow[i - 20] and not np.isnan(slow[i - 20]) else None,
        "mom60": _r((c[i] / c[i - 60] - 1) * 100) if i >= 60 else None,
        "vol_surge": _r(v20 / v100, 2) if v100 and not np.isnan(v100) and not np.isnan(v20) else None,
        "dollar_vol": float(c[i] * v20) if not np.isnan(v20) else None,
        "price": float(c[i]),
        "spy_up": float(spy_up),
        "breadth": breadth,
    }


def train_score(events: list[list], fields: list[str], spy: list, kind: int) -> dict | None:
    """Per factor and bucket: how much better (or worse) than average signals did vs SPY over SCORE_HORIZON."""
    F = {f: i for i, f in enumerate(fields)}
    rk = F[f"r{SCORE_HORIZON}"]
    data = []
    for e in events:
        if e[F["kind"]] != kind or e[rk] is None:
            continue
        di = e[F["di"]]
        if di + SCORE_HORIZON >= len(spy) or not spy[di] or not spy[di + SCORE_HORIZON]:
            continue
        data.append((e, e[rk] - (spy[di + SCORE_HORIZON] / spy[di] - 1) * 100))
    if len(data) < 100:
        return None
    base = float(np.mean([x for _, x in data]))
    adj = []
    for f in FACTORS:
        sums = [[0.0, 0] for _ in f["buckets"]]
        for e, x in data:
            v = e[F["dollar_vol"]] if f["key"] == "dollar_vol" else e[F[f["key"]]]
            b = bucket(f, v)
            if b is not None:
                sums[b][0] += x
                sums[b][1] += 1
        adj.append([((t / n - base) * n / (n + SCORE_SHRINK)) if n else 0.0 for t, n in sums])
    raws = sorted(_raw(adj, {f["key"]: (e[F["dollar_vol"]] if f["key"] == "dollar_vol" else e[F[f["key"]]]) for f in FACTORS})[0]
                  for e, _ in data)
    return {"base": base, "adj": adj, "raws": raws, "n": len(data)}


def _raw(adj: list, vals: dict) -> tuple[float, list]:
    total, parts = 0.0, []
    for f, a in zip(FACTORS, adj):
        b = bucket(f, vals.get(f["key"]))
        if b is None:
            continue
        total += a[b]
        parts.append([f["label"], f["buckets"][b][0], round(a[b], 2)])
    return total, parts


def score(model: dict | None, vals: dict) -> dict | None:
    if not model:
        return None
    raw, parts = _raw(model["adj"], vals)
    pct = float(np.searchsorted(model["raws"], raw, side="right")) / len(model["raws"]) * 100
    return {"score": int(round(pct)), "expected_vs_spy": round(model["base"] + raw, 1), "parts": parts}


def validate_score(events: list[list], fields: list[str], spy: list, kind: int, ref) -> dict | None:
    """Honest check of the strength score: fit it on the older half of the signals, then score the
    newer half (which the fit never saw) and see whether high scores actually did better."""
    F = {f: i for i, f in enumerate(fields)}
    rk = F[f"r{SCORE_HORIZON}"]
    usable = [e for e in events if e[F["kind"]] == kind and e[rk] is not None and e[F["di"]] + SCORE_HORIZON < len(spy)
              and spy[e[F["di"]]] and spy[e[F["di"]] + SCORE_HORIZON]]
    if len(usable) < 300:
        return None
    usable.sort(key=lambda e: e[F["di"]])
    split = usable[len(usable) // 2][F["di"]]
    model = train_score([e for e in usable if e[F["di"]] < split], fields, spy, kind)
    test = [e for e in usable if e[F["di"]] >= split]
    if not model or len(test) < 100:
        return None
    val = lambda e, k: e[F["dollar_vol"]] if k == "dollar_vol" else e[F[k]]
    scored = []
    for e in test:
        raw = _raw(model["adj"], {f["key"]: val(e, f["key"]) for f in FACTORS})[0]
        pct = np.searchsorted(model["raws"], raw, side="right") / len(model["raws"]) * 100
        di = e[F["di"]]
        scored.append((pct, e[rk] - (spy[di + SCORE_HORIZON] / spy[di] - 1) * 100))
    groups = []
    for lo, hi, label in ((0, 20, "0–19"), (20, 40, "20–39"), (40, 60, "40–59"), (60, 80, "60–79"), (80, 101, "80–100")):
        xs = [x for p_, x in scored if lo <= p_ < hi]
        groups.append({"label": label, "n": len(xs), "avg_vs_spy": _r(np.mean(xs)) if xs else None,
                       "beat_pct": _r(np.mean([x > 0 for x in xs]) * 100) if xs else None})
    top, bottom = groups[-1]["avg_vs_spy"], groups[0]["avg_vs_spy"]
    return {"trained_until": ref[split].date().isoformat(), "tested_signals": len(test),
            "groups": groups, "spread": _r(top - bottom) if top is not None and bottom is not None else None}


def build(prices: dict[str, pd.DataFrame], tickers: list[str], score_for: set[str] | None = None,
          removed: set[str] | None = None) -> tuple[dict, dict]:
    """Returns (summary for data.json, backtest events for events.json).

    removed: tickers no longer listed today (added back to limit survivorship bias).
    """
    bench = benchmark(prices)
    if bench is None:
        return {}, {}
    ref = bench.index
    ref_pos = pd.Index(ref)
    spy_up = (bench > bench.rolling(config.SLOW_MA).mean()).to_numpy()
    disp = ref[-DISPLAY_DAYS:]
    above = np.zeros(len(ref)); golden = np.zeros(len(ref)); counted = np.zeros(len(ref))
    cross_count = np.zeros(len(ref)); death_count = np.zeros(len(ref))
    score_for = score_for or set()
    removed = removed or set()
    surv = {"removed_tickers": 0, "removed_events": 0, "removed_trades": 0, "removed_too_short": 0}

    names, events, trades, shorts, current, death_rows = [], [], [], [], {}, []
    for t in tickers:
        df = prices.get(t)
        if df is None or t in config.WATCHLIST:
            continue
        p = _prep(df)
        if p is None:
            if t in removed:
                surv["removed_too_short"] += 1
            continue
        close, c, diff, slow = p["close"], p["c"], p["diff"], p["slow"]
        # A stock whose prices stop well before today was delisted or taken over: positions are
        # closed at its last price instead of being dropped (dropping them hides the losers).
        dead = close.index[-1] < ref[max(0, len(ref) - 6)]
        if dead and t not in removed:
            continue
        n_trades_before = len(trades) + len(shorts)

        # Breadth: is the stock above its 200-day, and is its 50-day above the 200-day?
        s200 = pd.Series(slow, index=close.index)
        valid = s200.notna()
        a = (close > s200).where(valid).reindex(ref, method="ffill", limit=3)
        g = (pd.Series(diff, index=close.index) > 0).where(valid).reindex(ref, method="ffill", limit=3)
        m = a.notna().to_numpy()
        above[m] += a[m].astype(float).to_numpy(); golden[m] += g[m].astype(float).to_numpy(); counted[m] += 1

        def ev(i: int, kind: int, exit_info=None):
            if c[i] < config.MIN_PRICE or not (p["vol20"][i] >= config.MIN_AVG_VOLUME):
                return None
            di = int(ref_pos.searchsorted(close.index[i], side="right")) - 1
            if di < 0:
                return None
            fwd = [_r((c[min(i + h, len(c) - 1)] / c[i] - 1) * 100) if i + h < len(c) or dead else None for h in HORIZONS]
            fx = _factors_at(p, i, bool(spy_up[di]), None)
            row = [len(names), di, kind, _r(c[i], 2), int(p["vol20"][i]), fx["from_high_pct"], int(bool(spy_up[di])), *fwd]
            if exit_info:
                j, still_open = exit_info
                still_open = still_open and not dead
                row += [_r((c[j] / c[i] - 1) * 100), j - i, int(still_open)]
            else:
                row += [None, None, None]
            row += [fx["mom60"], fx["slope200"], fx["vol_surge"], None, fx["dollar_vol"] and int(fx["dollar_vol"])]
            return row

        def portfolio_trade(i: int, short: bool):
            j, still_open = death_exit(diff, i, PORTFOLIO["max_hold_days"], up=short)
            flipped = diff[j] > 0 if short else diff[j] < 0
            gone = dead and still_open
            still_open = still_open and not dead
            return {"ticker": t, "buy_date": close.index[i], "buy": float(c[i]),
                    "sell_date": close.index[j], "sell": float(c[j]), "open": still_open,
                    "reason": "still held" if still_open else "delisted or removed: closed at last price" if gone else (
                        ("50-day climbed back above 200-day" if short else "50-day fell below 200-day")
                        if flipped else f"{PORTFOLIO['max_hold_days']} days up"),
                    "dollar_vol": float(c[i] * p["vol20"][i]), "close": close}

        liquid = lambda i: c[i] >= PORTFOLIO["min_price"] and p["vol20"][i] >= PORTFOLIO["min_avg_volume"]
        added = []
        for i in cross_indexes(diff):
            i = int(i)
            row = ev(i, 0, death_exit(diff, i))
            if row:
                added.append(row)
                cross_count[row[1]] += 1
            if liquid(i):
                trades.append(portfolio_trade(i, short=False))
        for i in death_indexes(diff):
            i = int(i)
            row = ev(i, KIND_DEATH, death_exit(diff, i, up=True))
            if row:
                added.append(row)
                death_count[row[1]] += 1
            if liquid(i):
                shorts.append(portfolio_trade(i, short=True))
        for k, pct in enumerate(APPROACH_LEVELS, start=1):
            for i in approach_starts(diff, slow, pct):
                row = ev(i, k)
                if row:
                    added.append(row)
        if added:
            names.append(t)
            events.extend(added)
        if t in removed:
            surv["removed_tickers"] += 1
            surv["removed_events"] += len(added)
            surv["removed_trades"] += len(trades) + len(shorts) - n_trades_before
        if dead:
            continue

        # Today's factor values, for the strength score and the death-cross list.
        last = len(c) - 1
        if t in score_for:
            current[t] = _factors_at(p, last, bool(spy_up[-1]), None)
        dr = death_row(p, close)
        if dr and c[last] >= config.MIN_PRICE and p["vol20"][last] >= config.MIN_AVG_VOLUME:
            dr.update(ticker=t, avg_volume=int(p["vol20"][last]), **{k: v for k, v in _factors_at(p, last, bool(spy_up[-1]), None).items()
                                                                     if k in ("from_high_pct", "mom60", "slope200", "vol_surge")})
            death_rows.append(dr)

    pct_above = [a / n * 100 if n else None for a, n in zip(above, counted)]
    fields = ["t", "di", "kind", "price", "avg_vol", "from_high_pct", "spy_up",
              *[f"r{h}" for h in HORIZONS], "r_exit", "exit_days", "open",
              "mom60", "slope200", "vol_surge", "breadth", "dollar_vol"]
    bi = fields.index("breadth")
    for e in events:
        e[bi] = _r(pct_above[e[1]])
    spy_list = [_r(v, 2) for v in bench]
    models = {"crossed": train_score(events, fields, spy_list, 0),
              "approaching": train_score(events, fields, spy_list, 1 + APPROACH_LEVELS.index(config.APPROACH_PCT)
                                         if config.APPROACH_PCT in APPROACH_LEVELS else 0)}
    validation = {"crossed": validate_score(events, fields, spy_list, 0, ref),
                  "approaching": validate_score(events, fields, spy_list, 1 + APPROACH_LEVELS.index(config.APPROACH_PCT)
                                                 if config.APPROACH_PCT in APPROACH_LEVELS else 0, ref)}
    now_breadth = _r(pct_above[-1])
    scores = {}
    for t, vals in current.items():
        vals["breadth"] = now_breadth
        scores[t] = {k: score(m, vals) for k, m in models.items()}

    n = len(disp)
    breadth = {
        "d": [d.date().isoformat() for d in disp],
        "above200": [_r(x) for x in pct_above[-n:]],
        "golden": [_r(g / c * 100) if c else None for g, c in zip(golden[-n:], counted[-n:])],
        "crosses": [int(x) for x in cross_count[-n:]],
        "deaths": [int(x) for x in death_count[-n:]],
    }
    bench_disp = bench.reindex(disp)
    summary = {
        "breadth": breadth,
        "spy": {"d": breadth["d"], "c": [_r(v, 2) for v in bench_disp]},
        "spy_above200": bool(spy_up[-1]),
        "portfolio": simulate(trades, bench, disp),
        "short_portfolio": simulate(shorts, bench, disp, short=True),
        "factors": FACTORS,
        "score_info": {k: ({"signals": m["n"], "base_vs_spy": round(m["base"], 1)} if m else None) for k, m in models.items()},
        "score_validation": validation,
        "survivorship": surv,
        "costs": {"per_side_pct": config.COST_PCT, "borrow_pct_yr": config.BORROW_PCT_YR},
        "death_rows": sorted(death_rows, key=lambda r: (r["status"] != "crossed", r.get("days_since_cross") or 0, r["gap_pct"])),
    }
    events_payload = {
        "fields": fields, "horizons": HORIZONS, "cost_per_side_pct": config.COST_PCT, "approach_levels": APPROACH_LEVELS, "death_kind": KIND_DEATH,
        "factors": FACTORS,
        "tickers": names, "dates": [d.date().isoformat() for d in ref], "spy": spy_list,
        "events": events,
    }
    return {**summary, "_scores": scores}, events_payload


def death_row(p: dict, close: pd.Series) -> dict | None:
    """Today's death-cross status: crossed below in the last RECENT_DAYS, or closing in from above."""
    diff, slow, c = p["diff"], p["slow"], p["c"]
    n, td, rd = len(diff), config.TREND_DAYS, config.RECENT_DAYS
    if n < td + rd + 2 or np.isnan(diff[-1]) or np.isnan(diff[-1 - td]):
        return None
    gap = diff[-1] / slow[-1] * 100
    out = {"price": _r(c[-1], 2), "gap_pct": _r(gap, 3), "gap_change_pct": _r((diff[-1] - diff[-1 - td]) / slow[-1] * 100, 3),
           "date": close.index[-1].date().isoformat()}
    if diff[-1] <= 0:
        for k in range(n - 1, n - rd - 2, -1):
            if diff[k - 1] > 0 >= diff[k]:
                return {**out, "status": "crossed", "cross_date": close.index[k].date().isoformat(), "days_since_cross": n - 1 - k}
        return None
    rate = (diff[-1] - diff[-1 - td]) / td
    if gap <= config.APPROACH_PCT and rate < 0:
        return {**out, "status": "approaching", "est_days_to_cross": _r(diff[-1] / -rate, 1)}
    return None


def simulate(trades: list[dict], bench: pd.Series, days: pd.DatetimeIndex, short: bool = False) -> dict:
    """Day-by-day paper portfolio over `days` following PORTFOLIO's rules.

    short=True sells short instead: the position size is set aside as collateral and the
    position is worth size + profit, so a short that doubles against you is worth nothing.
    """
    P = PORTFOLIO
    cost = config.COST_PCT / 100
    borrow_day = config.BORROW_PCT_YR / 100 / 252
    fees = 0.0
    val = (lambda h, px: max(0.0, h["shares"] * (2 * h["buy"] - px))) if short else (lambda h, px: h["shares"] * px)
    ret = (lambda b, x: (1 - x / b) * 100) if short else (lambda b, x: (x / b - 1) * 100)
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
        if short and held:  # daily fee for borrowing the shares
            fee = sum(h["cost"] for h in held) * borrow_day
            cash -= fee
            fees += fee
        for t in [h for h in held if not h["open"] and h["sell_date"].normalize() <= dn]:
            proceeds = val(t, t["sell"])
            cash += proceeds * (1 - cost)
            fees += proceeds * cost
            held.remove(t)
            done.append(t)
        equity = cash + sum(val(h, mark(h, d)) for h in held)
        for t in by_day.get(dn, []):
            size = equity * P["position_pct"] / 100
            if cash >= size and not any(h["ticker"] == t["ticker"] for h in held):
                t = dict(t, shares=size * (1 - cost) / t["buy"], cost=size)
                cash -= size
                fees += size * cost
                held.append(t)
        curve.append(cash + sum(val(h, mark(h, d)) for h in held))

    curve = np.array(curve)
    b = bench.reindex(days, method="ffill").to_numpy(dtype=float)
    bench_curve = P["start_cash"] * b / b[0] if len(b) and b[0] else np.full(len(days), np.nan)
    peak = np.maximum.accumulate(curve)
    net = lambda b, x: ret(b, x) - 2 * config.COST_PCT  # after the cost of opening and closing
    closed_rets = [net(t["buy"], t["sell"]) for t in done]

    def fmt(t, still):
        last = mark(t, days[-1]) if still else t["sell"]
        return {"ticker": t["ticker"], "buy_date": t["buy_date"].date().isoformat(), "buy": _r(t["buy"], 2),
                "sell_date": None if still else t["sell_date"].date().isoformat(), "sell": _r(last, 2),
                "ret_pct": _r(net(t["buy"], last)), "pnl": _r(val(t, last) * (1 - cost) - t["cost"], 0),
                "reason": "still held" if still else t["reason"]}

    return {
        "rules": P, "short": short,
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
        "fees": _r(fees, 0),
        "cost_per_side_pct": config.COST_PCT,
        **({"borrow_pct_yr": config.BORROW_PCT_YR} if short else {}),
        "open": [fmt(t, True) for t in sorted(held, key=lambda t: t["buy_date"], reverse=True)],
        "closed": [fmt(t, False) for t in sorted(done, key=lambda t: t["sell_date"], reverse=True)],
    }
