import numpy as np, pandas as pd
P = pd.read_parquet("research/out/prices.parquet")
spy = P.loc["SPY"]; spy_c = spy["Adj Close"]; spy_200 = spy["Close"].rolling(200).mean()
spy_ok = (spy["Close"] > spy_200)
rows = []
for t, df in P.groupby(level=0):
    if t == "SPY": continue
    df = df.droplevel(0)
    c, a, v = df["Close"], df["Adj Close"], df["Volume"]
    f, s = c.rolling(50).mean(), c.rolling(200).mean()
    diff = f - s
    cross = (diff > 0) & (diff.shift(1) <= 0)
    idx = np.where(cross.to_numpy())[0]
    ret = a.pct_change()
    delta = c.diff(); up = delta.clip(lower=0).rolling(14).mean(); dn = (-delta.clip(upper=0)).rolling(14).mean()
    rsi = 100 - 100 / (1 + up / dn)
    for i in idx:
        if i < 260 or s.iloc[i - 1] != s.iloc[i - 1]: continue
        d = c.index[i]
        # how long and how deep the 50-day was below the 200-day before this cross
        below = diff.iloc[:i][::-1]; n_below = int((below <= 0).cumprod().sum())
        seg = (diff / s).iloc[i - n_below:i]
        r = {"ticker": t, "date": d, "price": c.iloc[i],
             "slope200_20d": (s.iloc[i] / s.iloc[i - 20] - 1) * 100,
             "slope50_10d": (f.iloc[i] / f.iloc[i - 10] - 1) * 100,
             "px_vs_200": (c.iloc[i] / s.iloc[i] - 1) * 100,
             "px_vs_50": (c.iloc[i] / f.iloc[i] - 1) * 100,
             "rsi14": rsi.iloc[i],
             "vol_ratio": v.iloc[i - 9:i + 1].mean() / v.iloc[i - 59:i - 9].mean() if v.iloc[i - 59:i - 9].mean() else np.nan,
             "days_below": n_below, "depth_below": seg.min() * 100 if len(seg) else np.nan,
             "off_52w_high": (c.iloc[i] / c.iloc[i - 251:i + 1].max() - 1) * 100,
             "ret_3m_before": (a.iloc[i] / a.iloc[i - 63] - 1) * 100,
             "ret_6m_before": (a.iloc[i] / a.iloc[i - 126] - 1) * 100,
             "rs_3m_vs_spy": ((a.iloc[i] / a.iloc[i - 63]) / (spy_c.asof(d) / spy_c.asof(c.index[i - 63])) - 1) * 100,
             "vol_20d": ret.iloc[i - 19:i + 1].std() * np.sqrt(252) * 100,
             "spy_above_200": bool(spy_ok.asof(d)),
             "prior_crosses_2y": int(cross.iloc[max(0, i - 504):i].sum()),
             }
        for h in (21, 63, 126):
            if i + h < len(a):
                r[f"fwd_{h}"] = (a.iloc[i + h] / a.iloc[i] - 1) * 100
                r[f"xs_{h}"] = r[f"fwd_{h}"] - (spy_c.asof(c.index[i + h]) / spy_c.asof(d) - 1) * 100
        if i + 63 < len(a):
            r["maxdd_63"] = (a.iloc[i:i + 64].min() / a.iloc[i] - 1) * 100
            r["whipsaw_40"] = bool((diff.iloc[i + 1:i + 41] < 0).any())
        rows.append(r)
E = pd.DataFrame(rows)
E.to_parquet("research/out/events.parquet")
print(len(E), "crosses;", E.fwd_63.notna().sum(), "with 3-month outcome")
print(E[["fwd_21","fwd_63","fwd_126","xs_63","xs_126"]].describe().round(2))
print("whipsaw rate", E.whipsaw_40.mean().round(3))
for t in ["SNOW","PG"]:
    print(E[E.ticker==t][["date","fwd_63","fwd_126","xs_126","slope200_20d","depth_below","days_below","vol_ratio","rs_3m_vs_spy","spy_above_200","whipsaw_40"]].round(1).to_string(index=False))
