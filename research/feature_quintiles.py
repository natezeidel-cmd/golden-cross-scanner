import numpy as np, pandas as pd
E = pd.read_parquet("research/out/events.parquet")
E = E[E.xs_126.notna()].copy()
E["pop"] = E.xs_126 > 20       # beat the S&P 500 by 20+ points in 6 months
E["early"] = E.date < "2022-01-01"
feats = ["slope200_20d","slope50_10d","px_vs_200","px_vs_50","rsi14","vol_ratio","days_below","depth_below",
         "off_52w_high","ret_3m_before","ret_6m_before","rs_3m_vs_spy","vol_20d","prior_crosses_2y"]
print(f"base: n={len(E)} median xs6m={E.xs_126.median():.1f} beat-SPY={ (E.xs_126>0).mean()*100:.0f}% pop={E['pop'].mean()*100:.0f}%\n")
out = []
for f in feats:
    q = pd.qcut(E[f].rank(method="first"), 5, labels=False)
    g = E.groupby(q)
    tab = pd.DataFrame({"lo": g[f].min(), "hi": g[f].max(), "med_xs": g.xs_126.median(), "beat": g.xs_126.apply(lambda x: (x > 0).mean() * 100),
                        "pop": g["pop"].mean() * 100, "whip": g.whipsaw_40.mean() * 100})
    # stability: spread top-vs-bottom quintile in each half
    sp = []
    for half in (True, False):
        h = E[E.early == half]; qh = pd.qcut(h[f].rank(method="first"), 5, labels=False)
        m = h.groupby(qh).xs_126.median(); sp.append(m.iloc[-1] - m.iloc[0])
    out.append((f, tab.med_xs.iloc[-1] - tab.med_xs.iloc[0], sp[0], sp[1]))
    print(f"== {f}  (Q5-Q1 median excess: all {out[-1][1]:+.1f}, 2017-21 {sp[0]:+.1f}, 2022-26 {sp[1]:+.1f})")
    print(tab.round(1).to_string()); print()
for col in ["spy_above_200"]:
    print(E.groupby(col).agg(n=("xs_126","size"), med_xs=("xs_126","median"), pop=("pop","mean"), whip=("whipsaw_40","mean")).round(3))
