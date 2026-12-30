"""Desk analysis for the NZ traders: the numbers a professional checks before trading.

    python -m scanner.trader_tools brief --book long    # or --book short
    python -m scanner.trader_tools brief --book short --json

Prints, from the latest scan only (docs/data.json, docs/events.json, data/extras.json):
  1. Market regime: S&P trend, breadth, cross counts, sector leadership, and the exposure range the
     playbook (TRADING_PLAYBOOK.md) recommends for that regime.
  2. The book: each position's weight, profit, days held, distance to its stop, risk to the stop as
     % of the account, next earnings date and sector; total risk ("heat") and sector concentration.
  3. Candidates: for the long book the golden-cross lists, for the short book the death-cross list.
     For each: volatility (ATR), a suggested stop 2.5 ATRs away, a position size that risks 0.75% of
     the account at that stop, earnings timing, and the base rate: how past signals with the same
     setup did against the S&P over the next 3 months (from 2 years of history).
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

import numpy as np

from . import claude_trader as ct
from .dashboard import SECTORS as SECTOR_ETFS

ROOT = Path(__file__).resolve().parent.parent
EVENTS = ROOT / "docs" / "events.json"
EXTRAS = ROOT / "data" / "extras.json"

RISK_PER_TRADE = {"long": 0.75, "short": 0.6}   # % of the account lost if the stop is hit
MAX_ENTRY_PCT = {"long": 10.0, "short": 7.0}    # playbook caps at entry (the tool's hard cap is 20%)
ATR_STOP = 2.5          # shorts
LONG_ATR_STOP = 5.0     # longs: wide; tight stops destroyed the golden-cross edge in the 10-year test
HORIZON = 60
MIN_DOLLAR_VOL = 20e6


def _atr_pct(series: dict, n: int = 14) -> float | None:
    if not series or not series.get("h") or not series.get("l"):
        c = [x for x in (series or {}).get("c", []) if x]
        if len(c) < n + 1:
            return None
        ch = np.abs(np.diff(c[-(n + 1):])) / np.array(c[-(n + 1):-1])
        return float(ch.mean() * 100 * 1.25)  # close-to-close moves understate the true range a little
    h, l, c = (np.array([x if x is not None else np.nan for x in series[k]], dtype=float) for k in ("h", "l", "c"))
    prev = np.r_[np.nan, c[:-1]]
    tr = np.nanmax(np.vstack([h - l, np.abs(h - prev), np.abs(l - prev)]), axis=0)
    tr = tr[-n:]
    last = c[~np.isnan(c)][-1]
    return float(np.nanmean(tr) / last * 100) if last else None


def _bucket(factors: list, key: str, v):
    for f in factors:
        if f["key"] != key:
            continue
        if v is None:
            return None
        for i, (_, lo, hi) in enumerate(f["buckets"]):
            if (lo is None or v >= lo) and (hi is None or v < hi):
                return i
    return None


class BaseRates:
    """How past signals of one kind, in the same setup, did vs SPY over the next HORIZON days."""

    KEYS = ("spy_up", "from_high_pct", "mom60")

    def __init__(self):
        self.ok = EVENTS.exists()
        if not self.ok:
            return
        E = json.loads(EVENTS.read_text())
        F = {f: i for i, f in enumerate(E["fields"])}
        spy, self.factors, self.death_kind = E["spy"], E["factors"], E.get("death_kind")
        self.groups: dict = defaultdict(list)
        self.all: dict = defaultdict(list)
        rk = F[f"r{HORIZON}"]
        cost = 2 * E.get("cost_per_side_pct", 0.1)
        for e in E["events"]:
            r, di = e[rk], e[F["di"]]
            if r is None or di + HORIZON >= len(spy) or not spy[di] or not spy[di + HORIZON]:
                continue
            ex = r - (spy[di + HORIZON] / spy[di] - 1) * 100
            kind = e[F["kind"]]
            key = (kind, e[F["spy_up"]], _bucket(self.factors, "from_high_pct", e[F["from_high_pct"]]),
                   _bucket(self.factors, "mom60", e[F["mom60"]]))
            self.groups[key].append((r - cost, ex))
            self.all[kind].append((r - cost, ex))

    def lookup(self, kind: int, spy_up: bool, from_high, mom60) -> dict | None:
        if not self.ok:
            return None
        key = (kind, int(spy_up), _bucket(self.factors, "from_high_pct", from_high), _bucket(self.factors, "mom60", mom60))
        xs = self.groups.get(key) or []
        scope = "same setup"
        if len(xs) < 25:
            xs, scope = self.all.get(kind, []), "all signals of this kind (too few in the same setup)"
        if not xs:
            return None
        r = np.array([a for a, _ in xs])
        ex = np.array([b for _, b in xs])
        return {"n": len(xs), "scope": scope, "avg_return_pct": round(float(r.mean()), 1),
                "avg_vs_spy_pct": round(float(ex.mean()), 1), "beat_spy_pct": round(float((ex > 0).mean() * 100)),
                "up_pct": round(float((r > 0).mean() * 100))}


def regime(d: dict) -> dict:
    br = d.get("breadth") or {}
    above = [x for x in br.get("above200", []) if x is not None]
    now = above[-1] if above else None
    month_ago = above[-22] if len(above) > 22 else None
    spy = (d.get("spy") or {}).get("c") or []
    spy = [x for x in spy if x]
    r = lambda n: round((spy[-1] / spy[-1 - n] - 1) * 100, 1) if len(spy) > n else None
    sma = lambda n: float(np.mean(spy[-n:])) if len(spy) >= n else None
    up200 = bool(d.get("spy_above200"))
    above50 = bool(spy and sma(50) and spy[-1] > sma(50))
    g20 = sum((br.get("crosses") or [])[-20:])
    d20 = sum((br.get("deaths") or [])[-20:])
    if up200 and (now or 0) >= 55:
        label = "risk-on"
    elif not up200 and (now or 100) < 35:
        label = "washed-out"
    elif not up200:
        label = "risk-off"
    else:
        label = "neutral"
    long_rng = {"risk-on": "80–100%", "neutral": "50–75%", "risk-off": "25–50%", "washed-out": "30–60% (selective; rebounds are likely)"}[label]
    short_rng = {"risk-on": "0–15%", "neutral": "15–35%", "risk-off": "40–70%", "washed-out": "10–25% (shorts get squeezed in rebounds)"}[label]
    secs = sorted(d.get("sectors", []), key=lambda s: s.get("vs_spy_3m") or 0)
    return {"label": label, "spy_above_200d": up200, "spy_above_50d": above50, "spy_1m_pct": r(21), "spy_3m_pct": r(63),
            "pct_stocks_above_200d": now, "breadth_change_1m": round(now - month_ago, 1) if now is not None and month_ago is not None else None,
            "golden_crosses_20d": g20, "death_crosses_20d": d20,
            "leading_sectors": [f"{s['name']} {s['vs_spy_3m']:+.1f}%" for s in secs[::-1][:3] if s.get("vs_spy_3m") is not None],
            "lagging_sectors": [f"{s['name']} {s['vs_spy_3m']:+.1f}%" for s in secs[:3] if s.get("vs_spy_3m") is not None],
            "target_invested_long": long_rng, "target_shorted": short_rng}


def _days_to(d: str | None) -> int | None:
    if not d:
        return None
    try:
        return (date.fromisoformat(d) - date.today()).days
    except ValueError:
        return None


def book_report(kind: str, d: dict, px: dict) -> dict:
    b = ct.load_book(kind)
    b.setdefault("kind", kind)
    v = ct.valuation(b, px)
    total = v["total"]
    extras = json.loads(EXTRAS.read_text()) if EXTRAS.exists() else {}
    info = {r["ticker"]: r for r in d.get("death_rows", []) + d.get("rows", [])}
    short = kind == "short"
    pos, heat, sectors = [], 0.0, defaultdict(float)
    for p in v["positions"]:
        t, price, stop = p["ticker"], p["price"], p.get("stop")
        risk = abs(stop - price) * p["shares"] / total * 100 if stop and total > 0 else None
        if risk is not None and ((short and stop <= p["avg_price"]) or (not short and stop >= p["avg_price"])):
            risk_note = "stop locks in a profit"
        else:
            risk_note = ""
        heat += risk or 0
        etf = {k: f"{v[0]} (sector ETF)" for k, v in SECTOR_ETFS.items()} | {"SPY": "Broad market (S&P 500)",
               "QQQ": "Broad market (Nasdaq-100)", "DIA": "Broad market (Dow)", "IWM": "Broad market (small caps)"}
        sec = etf.get(t) or (info.get(t) or {}).get("sector") or extras.get(t, {}).get("sector") or "Unknown"
        sectors[sec] += p["weight_pct"] or 0
        earn = (info.get(t) or {}).get("earnings") or extras.get(t, {}).get("earnings")
        pos.append({"ticker": t, "weight_pct": p["weight_pct"], "ret_pct": p["ret_pct"], "opened": p["opened"],
                    "days_held": _days_to(p["opened"]) and -_days_to(p["opened"]),
                    "price": price, "stop": stop, "to_stop_pct": round((stop / price - 1) * 100, 1) if stop and price else None,
                    "risk_to_stop_pct_of_account": round(risk, 2) if risk is not None else None, "note": risk_note,
                    "sector": sec, "earnings": earn, "earnings_in_days": _days_to(earn)})
    lessons = [t for t in b["trades"] if t.get("lesson")][-8:]
    vals = [h.get("value") for h in b.get("history", []) if h.get("value")] + [total]
    peak = max(vals) if vals else total
    dd = round((total / peak - 1) * 100, 2) if peak else 0.0
    return {"value": total, "return_pct": v["return_pct"], "spy_return_pct": v.get("spy_return_pct"),
            "cash": v["cash"], **({"shorted_pct": v.get("short_exposure_pct")} if short else
                                  {"invested_pct": round((total - v["cash"]) / total * 100, 1) if total else None}),
            "fees_paid": v.get("fees_paid"), "drawdown_from_peak_pct": dd,
            "brake": "halve new sizes" if dd <= -8 and dd > -12 else "no new positions" if dd <= -12 else "none",
            "positions": pos, "heat_pct": round(heat, 2),
            "sector_weights_pct": {k: round(x, 1) for k, x in sorted(sectors.items(), key=lambda kv: -kv[1])},
            "unreviewed_closes": [f"{t['date']} {t['side']} {t['ticker']} {t.get('ret_pct')}%" for t in b["trades"]
                                  if t["side"] in ("SELL", "COVER") and not t.get("lesson")],
            "recent_lessons": [f"{t['ticker']}: {t['lesson']}" for t in lessons],
            "recent_notes": [f"{n['date']}: {n['text']}" for n in b.get("notes", [])[-5:]]}


def candidates(kind: str, d: dict, equity: float, held: set, limit: int = 25) -> list[dict]:
    br = BaseRates()
    spy_up = bool(d.get("spy_above200"))
    short = kind == "short"
    if short:
        pool = [r for r in d.get("death_rows", []) if r.get("series")]
        ev_kind = None if not br.ok else br.death_kind
    else:
        pool = [r for r in d.get("rows", []) if not r.get("is_index")]
    out = []
    for r in pool:
        price, vol = r.get("price"), r.get("avg_volume") or 0
        if not price or price < 5 or price * vol < MIN_DOLLAR_VOL:
            continue
        atr = _atr_pct(r.get("series"))
        if short:
            stop_dist = ATR_STOP * atr if atr else 15
        else:  # longs: below the trend, not inside the noise (10-year exit test, TRADING_PLAYBOOK.md section 3)
            to200 = (1 - 0.97 * r["slow_ma"] / price) * 100 if r.get("slow_ma") else 0
            stop_dist = min(25.0, max(LONG_ATR_STOP * atr if atr else 15, to200, 8.0))
        size = min(equity * RISK_PER_TRADE[kind] / stop_dist, equity * MAX_ENTRY_PCT[kind] / 100) if stop_dist else None
        if short:
            kind_code = ev_kind
            base = br.lookup(kind_code, spy_up, r.get("from_high_pct"), r.get("mom60")) if kind_code is not None else None
            if base:  # a short profits from the opposite of the buyer's return
                base = {**base, "short_avg_return_pct": round(-base["avg_return_pct"] - 0.4, 1),
                        "short_win_pct": 100 - base["up_pct"]}
        else:
            kind_code = 0 if r.get("status") == "crossed" else 2
            mom = None
            S = r.get("series") or {}
            c = [x for x in S.get("c", []) if x]
            if len(c) > 61:
                mom = (c[-1] / c[-61] - 1) * 100
            base = br.lookup(kind_code, spy_up, r.get("from_high_pct"), mom)
        earn = r.get("earnings")
        out.append({
            "ticker": r["ticker"], "name": (r.get("name") or "")[:30], "status": r.get("status"),
            "days_since_cross": r.get("days_since_cross"), "est_days_to_cross": r.get("est_days_to_cross"),
            "held": r["ticker"] in held, "price": price, "sector": r.get("sector"),
            "dollar_volume_m": round(price * vol / 1e6), "market_cap_b": round(r["market_cap"] / 1e9, 1) if r.get("market_cap") else None,
            "pe": r.get("pe"), "from_high_pct": r.get("from_high_pct"), "mom60_pct": r.get("mom60"),
            "score": r.get("score"), "study_tags": (["BEST SETUP"] if r.get("best_setup") else []) + (r.get("tags") or []), "rs_3m_vs_spy": r.get("rs_3m"), "analyst": r.get("analyst_rating"), "upgrades_30d": r.get("upgrades_30d"),
            "insider_buys_90d": r.get("insider_buys_90d"),
            "earnings": earn, "earnings_in_days": _days_to(earn),
            "atr_pct": round(atr, 2) if atr else None,
            "suggested_stop": round(price * (1 + stop_dist / 100) if short else price * (1 - stop_dist / 100), 2),
            "suggested_size": round(size, -2) if size else None,
            "base_rate_3m": base,
            "headlines": [n.get("title") for n in (r.get("news") or [])[:3]],
        })
    key = (lambda x: (x["days_since_cross"] if x["status"] == "crossed" else 50 + (x["est_days_to_cross"] or 50))) if short \
        else (lambda x: -(x["score"] or 0))
    return sorted(out, key=key)[:limit]


def brief(kind: str) -> dict:
    d = ct.load_data()
    px, day = ct.load_prices()
    book = book_report(kind, d, px)
    held = {p["ticker"] for p in book["positions"]}
    return {"book": kind, "prices_as_of": d.get("quotes_time") or d.get("generated"), "scan_date": day,
            "regime": regime(d), "account": book,
            "score_validation": {k: (v and {"spread_top_minus_bottom": v.get("spread"), "tested": v.get("tested_signals")})
                                 for k, v in (d.get("score_validation") or {}).items()},
            "candidates": candidates(kind, d, book["value"], held),
            "rules": {"risk_per_trade_pct": RISK_PER_TRADE[kind], "max_entry_pct": MAX_ENTRY_PCT[kind],
                      "stop_atr_multiple": ATR_STOP, "min_dollar_volume_m": MIN_DOLLAR_VOL / 1e6}}


def _print(rep: dict) -> None:
    R, A = rep["regime"], rep["account"]
    print(f"=== NZ {'shorts' if rep['book'] == 'short' else '$100k'} desk brief · prices {rep['prices_as_of']} ===")
    print(f"\nREGIME: {R['label'].upper()} · S&P {'above' if R['spy_above_200d'] else 'below'} 200d, "
          f"{'above' if R['spy_above_50d'] else 'below'} 50d · S&P 1m {R['spy_1m_pct']}% 3m {R['spy_3m_pct']}% · "
          f"{R['pct_stocks_above_200d']}% of stocks above 200d ({R['breadth_change_1m'] if R['breadth_change_1m'] is not None else '?'} pts in a month) · "
          f"golden/death crosses 20d: {R['golden_crosses_20d']}/{R['death_crosses_20d']}")
    print(f"Leading: {', '.join(R['leading_sectors'])} · Lagging: {', '.join(R['lagging_sectors'])}")
    print(f"Playbook target: {'shorted ' + R['target_shorted'] if rep['book'] == 'short' else 'invested ' + R['target_invested_long']}")
    sv = rep["score_validation"]
    print("Strength score out-of-sample (top minus bottom group, vs S&P):",
          ", ".join(f"{k} {v['spread_top_minus_bottom']}" for k, v in sv.items() if v) or "not available")
    print(f"\nACCOUNT: ${A['value']:,.0f} ({A['return_pct']}%, S&P {A.get('spy_return_pct')}%) · cash ${A['cash']:,.0f} · "
          f"{'shorted ' + str(A.get('shorted_pct')) if rep['book'] == 'short' else 'invested ' + str(A.get('invested_pct'))}% · "
          f"heat {A['heat_pct']}% · drawdown {A['drawdown_from_peak_pct']}% (brake: {A['brake']}) · fees ${A.get('fees_paid') or 0:,.0f}")
    print("Sectors:", ", ".join(f"{k} {v}%" for k, v in A["sector_weights_pct"].items()) or "none")
    for p in A["positions"]:
        print(f"  {p['ticker']:6} {p['weight_pct']}% ret {p['ret_pct']}% held {p['days_held']}d stop {p['stop']} "
              f"({p['to_stop_pct']}%) risk {p['risk_to_stop_pct_of_account']}% {p['note']} · {p['sector']} · "
              f"earnings {p['earnings'] or '?'}{' (' + str(p['earnings_in_days']) + 'd)' if p['earnings_in_days'] is not None else ''}")
    if A["unreviewed_closes"]:
        print("Closed trades needing a lesson:", "; ".join(A["unreviewed_closes"]))
    if A["recent_lessons"]:
        print("Recent lessons:", " | ".join(A["recent_lessons"]))
    if A["recent_notes"]:
        print("Recent notes:", " | ".join(A["recent_notes"]))
    print(f"\nCANDIDATES (size risks {rep['rules']['risk_per_trade_pct']}% at "
          f"{'a ' + str(rep['rules']['stop_atr_multiple']) + '-ATR stop' if rep['book'] == 'short' else 'a wide stop (5 ATR or 3% under the 200-day, 8-25%)'}, "
          f"capped at {rep['rules']['max_entry_pct']}%; base rate = past same-setup signals, 3 months, after costs):")
    for c in rep["candidates"]:
        b = c["base_rate_3m"] or {}
        side = (f"short avg {b.get('short_avg_return_pct')}% win {b.get('short_win_pct')}%" if rep["book"] == "short"
                else f"avg {b.get('avg_return_pct')}% vs S&P {b.get('avg_vs_spy_pct')}% beat {b.get('beat_spy_pct')}%")
        when = (f"crossed {c['days_since_cross']}d ago" if c["status"] == "crossed" else f"~{c['est_days_to_cross']}d to cross")
        print(f"  {c['ticker']:6} {'[HELD] ' if c['held'] else ''}{c['name']} · {c['sector'] or '?'} · {when} · ${c['price']} · "
              f"${c['dollar_volume_m']}M/day · cap {c['market_cap_b']}B · P/E {c['pe']} · {c['from_high_pct']}% from high · "
              f"score {c['score']} · tags {'/'.join(c['study_tags']) or '-'} · ATR {c['atr_pct']}% · stop {c['suggested_stop']} · size ${c['suggested_size'] or 0:,.0f} · "
              f"earnings {c['earnings'] or '?'}{' (' + str(c['earnings_in_days']) + 'd)' if c['earnings_in_days'] is not None else ''} · "
              f"base rate n={b.get('n')} {side}")
        if c["headlines"]:
            print("         news:", " | ".join(h for h in c["headlines"] if h))


def main(argv: list[str]) -> None:
    kind = argv[argv.index("--book") + 1] if "--book" in argv else "long"
    rep = brief(kind)
    if "--json" in argv:
        print(json.dumps(rep, indent=1, default=str))
    else:
        _print(rep)


if __name__ == "__main__":
    main(sys.argv[1:] or ["brief"])
