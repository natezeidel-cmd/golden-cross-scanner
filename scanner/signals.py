"""Golden-cross detection on a daily close series."""
from __future__ import annotations

import math

import pandas as pd

from . import config


def analyze(close: pd.Series, volume: pd.Series | None = None) -> dict | None:
    """Return a dict describing the ticker's state, or None if there is too little data.

    status is one of: "crossed" (golden cross within RECENT_DAYS, fast MA still above),
    "approaching" (fast MA below, within APPROACH_PCT and gap narrowing), or None.
    """
    close = close.dropna()
    need = config.SLOW_MA + max(config.TREND_DAYS, config.RECENT_DAYS) + 2
    if len(close) < need:
        return None

    fast = close.rolling(config.FAST_MA).mean()
    slow = close.rolling(config.SLOW_MA).mean()
    diff = (fast - slow).dropna()
    if len(diff) < max(config.TREND_DAYS, config.RECENT_DAYS) + 2:
        return None

    price = float(close.iloc[-1])
    f, s, d = float(fast.iloc[-1]), float(slow.iloc[-1]), float(diff.iloc[-1])
    gap_pct = d / s * 100 if s else math.nan

    avg_vol = None
    if volume is not None:
        v = volume.reindex(close.index).dropna()
        if len(v):
            avg_vol = float(v.iloc[-20:].mean())

    # Change in the gap per day over the trend window (positive = fast MA catching up).
    d_then = float(diff.iloc[-1 - config.TREND_DAYS])
    rate = (d - d_then) / config.TREND_DAYS

    result = {
        "date": close.index[-1].date().isoformat(),
        "price": price,
        "fast_ma": f,
        "slow_ma": s,
        "gap_pct": gap_pct,
        "gap_change_pct": (d - d_then) / s * 100 if s else math.nan,
        "avg_volume": avg_vol,
        "status": None,
        "cross_date": None,
        "days_since_cross": None,
        "est_days_to_cross": None,
    }

    if d > 0:
        # Look for an upward cross in the last RECENT_DAYS bars.
        window = diff.iloc[-(config.RECENT_DAYS + 2):]
        for i in range(len(window) - 1, 0, -1):
            if window.iloc[i - 1] <= 0 < window.iloc[i]:
                result["status"] = "crossed"
                result["cross_date"] = window.index[i].date().isoformat()
                result["days_since_cross"] = len(window) - 1 - i
                break
    elif abs(gap_pct) <= config.APPROACH_PCT and rate > 0:
        result["status"] = "approaching"
        result["est_days_to_cross"] = -d / rate
    result.update(traits(close, fast, slow, diff, result["cross_date"]))
    return result


TAG_HELP = {
    "Strong": "50-day rising fast or price 8%+ above the 200-day. In 10 years of large caps only ~4% of these "
              "fell back below within 2 months, vs 14% of all golden crosses.",
    "Recovery": "Bouncing off a deep dip. More likely to jump 20%+ ahead of the S&P 500 in 6 months (~21% vs 15%), "
                "but also more likely to badly lag it.",
    "Weak": "Shallow dip, flat 50-day, price close to the 200-day. About 29% fell back below within 2 months.",
}


def leader(close: pd.Series, spy: pd.Series | None, tags: list[str]) -> dict:
    """3-month performance vs the S&P 500, and the "Best setup" flag (Strong and beating the S&P).

    In the 10-year entry/exit test (research/improve.py) Strong crosses that were also beating the S&P were
    the best group in both 2017-21 and 2022-26 when held until the death cross: on average +5 to +7 points
    ahead of the S&P per trade, but from a few big winners; only ~33-43% of trades beat it.
    """
    out = {"rs_3m": None, "best_setup": False}
    c = close.dropna()
    if spy is None or len(c) < 64:
        return out
    s = spy.reindex(c.index).ffill()
    if pd.isna(s.iloc[-1]) or pd.isna(s.iloc[-64]) or not s.iloc[-64]:
        return out
    out["rs_3m"] = float(((c.iloc[-1] / c.iloc[-64]) / (s.iloc[-1] / s.iloc[-64]) - 1) * 100)
    out["best_setup"] = bool("Strong" in tags and out["rs_3m"] > 0)
    return out


BEST_HELP = ("Strong and beating the S&P 500 over the last 3 months. The best group in a 10-year test in both "
             "2017-21 and 2022-26 when held until the death cross: on average 5-7 points ahead of the S&P per trade, "
             "but driven by a few big winners; only about 4 in 10 trades beat the S&P. Tight stops destroyed the edge.")


def traits(close, fast, slow, diff, cross_date) -> dict:
    """Traits that a 10-year study of ~3,600 large-cap golden crosses found mattered (see research/README.md).

    Strong   - 50-day rising fast (>=2.7% in 10 days) or price >=8% above the 200-day: false crosses
               (falling back below within 40 days) drop from about 14% to 4%.
    Recovery - the 50-day sank >=10% below the 200-day first, or price is >=15% under its 52-week high:
               the chance of beating the S&P 500 by 20+ points in 6 months rises from ~15% to ~21%,
               but so does the chance of lagging it by 20+.
    Weak     - shallow dip, flat 50-day, price close to the 200-day: about 29% are false crosses.
    """
    out = {"slope50_10d": None, "px_vs_200": None, "off_52w_high": None, "depth_below": None, "tags": []}
    if len(fast.dropna()) < 11:
        return out
    price, f, s = float(close.iloc[-1]), float(fast.iloc[-1]), float(slow.iloc[-1])
    out["slope50_10d"] = (f / float(fast.iloc[-11]) - 1) * 100
    out["px_vs_200"] = (price / s - 1) * 100
    out["off_52w_high"] = (price / float(close.iloc[-252:].max()) - 1) * 100
    # Deepest the 50-day got below the 200-day in the stretch before the cross (or the current stretch).
    gap = diff / slow.reindex(diff.index)
    end = gap.index.get_loc(pd.Timestamp(cross_date)) if cross_date else len(gap)
    i = end - 1
    while i >= 0 and gap.iloc[i] <= 0:
        i -= 1
    seg = gap.iloc[i + 1:end]
    out["depth_below"] = float(seg.min()) * 100 if len(seg) else 0.0
    strong = out["slope50_10d"] >= 2.7 or out["px_vs_200"] >= 8
    recovery = out["depth_below"] <= -10 or out["off_52w_high"] <= -15
    if strong:
        out["tags"].append("Strong")
    if recovery:
        out["tags"].append("Recovery")
    if not strong and not recovery and out["depth_below"] > -5 and out["slope50_10d"] < 1.9:
        out["tags"].append("Weak")
    return out
