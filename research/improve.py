"""Which entry, exit and filter rules turn a golden cross into an edge? (10-year test)

Needs research/out/prices.parquet from fetch_prices.py. Writes research/out/improve.md and prints it.

Every combination of
  entry:  on the cross day | after it holds 3 days | on the first pullback to the 50-day (within 30 days)
  exit:   hold 6 months | death cross | close below the 50-day | trailing stop 3x daily range | trailing + time stop
  filter: none | beating the S&P (3 months) | S&P above its 200-day | both | not Weak | Strong
is tested trade by trade against the S&P 500 over the same days, after 0.2% round-trip costs, separately in
2017-21 and 2022-26. A rule only counts if it works in both halves.
"""
from __future__ import annotations

import itertools
import os

import numpy as np
import pandas as pd

COST = 0.2
MAX_HOLD = 252
OUT = "research/out"


def atr_pct(a: np.ndarray, k: int) -> float:
    r = np.abs(np.diff(a[max(0, k - 15):k + 1]) / a[max(0, k - 15):k])
    return float(np.nanmean(r) * 100 * 1.25) if len(r) else 2.0


def main() -> None:
    P = pd.read_parquet(f"{OUT}/prices.parquet")
    spy = P.loc["SPY"]
    spy_a = spy["Adj Close"]
    spy_up = spy["Close"] > spy["Close"].rolling(200).mean()
    trades = []
    for t, df in P.groupby(level=0):
        if t == "SPY":
            continue
        df = df.droplevel(0)
        c = df["Close"].to_numpy(float)
        a = df["Adj Close"].to_numpy(float)
        dates = df.index
        f = pd.Series(c).rolling(50).mean().to_numpy()
        s = pd.Series(c).rolling(200).mean().to_numpy()
        d = f - s
        sa = spy_a.reindex(dates).ffill().to_numpy(float)
        su = spy_up.reindex(dates).ffill().fillna(False).to_numpy(bool)
        n = len(c)
        crosses = [i for i in range(261, n) if d[i] > 0 >= d[i - 1] and not np.isnan(d[i - 1])]
        for i in crosses:
            # tags at the cross (same rules as scanner/signals.traits)
            slope = (f[i] / f[i - 10] - 1) * 100
            pxv = (c[i] / s[i] - 1) * 100
            off = (c[i] / np.nanmax(c[max(0, i - 251):i + 1]) - 1) * 100
            j = i - 1
            while j >= 0 and d[j] <= 0:
                j -= 1
            seg = d[j + 1:i] / s[j + 1:i]
            depth = float(np.nanmin(seg) * 100) if len(seg) else 0.0
            strong = slope >= 2.7 or pxv >= 8
            recov = depth <= -10 or off <= -15
            weak = not strong and not recov and depth > -5 and slope < 1.9

            entries = {"cross day": i}
            if i + 3 < n and (d[i + 1:i + 4] > 0).all():
                entries["held 3 days"] = i + 3
            for k in range(i + 1, min(n, i + 31)):
                if d[k] <= 0:
                    break
                if c[k] <= f[k] * 1.01:
                    entries["pullback to 50-day"] = k
                    break
            for ename, k in entries.items():
                if k + 5 >= n or k < 64:
                    continue
                rs = (a[k] / a[k - 63]) / (sa[k] / sa[k - 63]) - 1
                atr = atr_pct(a, k)
                exits = {}
                end = min(n - 1, k + MAX_HOLD)
                exits["hold 6 months"] = min(n - 1, k + 126) if k + 126 < n else None
                exits["death cross"] = next((m for m in range(k + 1, end + 1) if d[m] < 0), end)
                exits["close below 50-day"] = next((m for m in range(k + 5, end + 1) if c[m] < f[m]), end)
                peak, trail, trail_t = a[k], None, None
                for m in range(k + 1, end + 1):
                    peak = max(peak, a[m])
                    hit = a[m] < peak * (1 - 3 * atr / 100)
                    if trail is None and hit:
                        trail = m
                    if trail_t is None and (hit or (m - k == 40 and a[m] / a[k] < 1.02)):
                        trail_t = m
                    if trail is not None and trail_t is not None:
                        break
                death = exits["death cross"]
                for tgt in (10, 15, 20, 30):
                    hit = next((m for m in range(k + 1, death + 1) if a[m] >= a[k] * (1 + tgt / 100)), None)
                    exits[f"take +{tgt}% (else death cross)"] = hit or death
                    exits[f"half at +{tgt}%, rest at death cross"] = ("half", hit, death)
                exits["trailing stop"] = trail or end
                exits["trailing + time stop"] = trail_t or end
                for xname, m in exits.items():
                    if isinstance(m, tuple):  # half off at the target, the rest at the death cross
                        _, hit, death = m
                        if death == end and end == n - 1 and death - k < 126:
                            continue
                        h = hit if hit is not None else death
                        ret = 0.5 * (a[h] / a[k] - 1) * 100 + 0.5 * (a[death] / a[k] - 1) * 100 - COST
                        sret = 0.5 * (sa[h] / sa[k] - 1) * 100 + 0.5 * (sa[death] / sa[k] - 1) * 100
                        m = round((h + death) / 2)
                        trades.append((t, dates[k], ename, xname, ret, ret - sret, m - k, rs > 0, bool(su[k]),
                                       strong, recov, weak))
                        continue
                    if m is None or (m == end and end == n - 1 and m - k < 126):
                        continue  # trade still open at the end of the data
                    ret = (a[m] / a[k] - 1) * 100 - COST
                    sret = (sa[m] / sa[k] - 1) * 100
                    trades.append((t, dates[k], ename, xname, ret, ret - sret, m - k, rs > 0, bool(su[k]),
                                   strong, recov, weak))
    T = pd.DataFrame(trades, columns=["ticker", "date", "entry", "exit", "ret", "xs", "days", "rs_pos",
                                      "mkt_up", "strong", "recov", "weak"])
    T["half"] = np.where(T.date < "2022-01-01", "2017-21", "2022-26")
    filters = {"none": T.index == T.index, "beating S&P": T.rs_pos, "S&P uptrend": T.mkt_up,
               "beating S&P + S&P uptrend": T.rs_pos & T.mkt_up, "not Weak": ~T.weak, "Strong": T.strong,
               "Strong + beating S&P": T.strong & T.rs_pos}
    rows = []
    for (e, x), (fn, fm) in itertools.product(T.groupby(["entry", "exit"]).groups.keys(), filters.items()):
        sub = T[(T.entry == e) & (T.exit == x) & fm]
        r = {"entry": e, "exit": x, "filter": fn}
        ok = True
        for h in ("2017-21", "2022-26"):
            g = sub[sub.half == h]
            if len(g) < 80:
                ok = False
                r[h] = None
                continue
            per_yr = g["xs"].mean() / g["days"].mean() * 252
            r[h] = {"n": len(g), "avg_xs": g["xs"].mean(), "med_xs": g["xs"].median(), "beat": (g["xs"] > 0).mean() * 100,
                    "days": g["days"].mean(), "xs_per_year": per_yr}
            ok = ok and g["xs"].mean() > 0 and g["xs"].median() > -1
        r["both_halves"] = ok
        r["worst_half_per_year"] = (min(r[h]["xs_per_year"] for h in ("2017-21", "2022-26"))
                                    if r["2017-21"] and r["2022-26"] else np.nan)
        rows.append(r)
    R = pd.DataFrame(rows).sort_values(["both_halves", "worst_half_per_year"], ascending=False, na_position="last")
    os.makedirs(OUT, exist_ok=True)
    fmt = lambda v: "–" if not v else (f"n={v['n']} avg {v['avg_xs']:+.1f} med {v['med_xs']:+.1f} beat {v['beat']:.0f}% "
                                       f"{v['days']:.0f}d → {v['xs_per_year']:+.1f}/yr")
    lines = ["# Entry / exit / filter test (vs S&P 500, after 0.2% costs)", "",
             f"{len(T):,} trades from {T.ticker.nunique()} stocks. 'xs' = return minus the S&P's over the same days; "
             "'/yr' = average excess per trade scaled to a year of holding. ✓ = positive average and a median "
             "no worse than −1 point in both halves.", "",
             "| ✓ | Entry | Exit | Filter | 2017-21 | 2022-26 |", "|---|---|---|---|---|---|"]
    for _, r in R.iterrows():
        lines.append(f"| {'✓' if r.both_halves else ''} | {r.entry} | {r.exit} | {r['filter']} | {fmt(r['2017-21'])} | {fmt(r['2022-26'])} |")
    md = "\n".join(lines)
    open(f"{OUT}/improve.md", "w").write(md)
    print(md[:20000])
    R.to_json(f"{OUT}/improve.json", orient="records", default_handler=str)


if __name__ == "__main__":
    main()
