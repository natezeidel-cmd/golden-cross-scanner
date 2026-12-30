import pandas as pd
E = pd.read_parquet("research/out/events.parquet")
E = E[E.xs_126.notna()].copy(); E["early"] = E.date < "2022-01-01"
def rep(name, m):
    out = [name]
    for lab, sub in (("all", E), ("2017-21", E[E.early]), ("2022-26", E[~E.early])):
        s = sub[m.loc[sub.index]]
        out.append(f"{lab}: n={len(s):4d} med={s.xs_126.median():+5.1f} beat={(s.xs_126>0).mean()*100:3.0f}% pop={(s.xs_126>20).mean()*100:3.0f}% flop={(s.xs_126<-20).mean()*100:3.0f}% whip={s.whipsaw_40.mean()*100:3.0f}% dd={s.maxdd_63.median():+5.1f}")
    print(" | ".join(out))
T = pd.Series(True, index=E.index)
rep("ALL golden crosses        ", T)
rep("deep dip (<=-10% below)    ", E.depth_below <= -10)
rep("steep 50d (>=2.7%/10d)     ", E.slope50_10d >= 2.7)
rep("off high >=15%             ", E.off_52w_high <= -15)
rep("market up (SPY>200d)       ", E.spy_above_200)
rep("vol surge (>=1.2x)         ", E.vol_ratio >= 1.2)
rep("low vol (<=21%)            ", E.vol_20d <= 21.5)
rep("dip + steep                ", (E.depth_below <= -10) & (E.slope50_10d >= 2.7))
rep("dip + steep + mkt up       ", (E.depth_below <= -10) & (E.slope50_10d >= 2.7) & E.spy_above_200)
rep("dip + px>=8% over 200 + mkt", (E.depth_below <= -10) & (E.px_vs_200 >= 8) & E.spy_above_200)
rep("shallow (> -5%) + flat 50d ", (E.depth_below > -5) & (E.slope50_10d < 1.9))
print()
strong = (E.slope50_10d >= 2.7) | (E.px_vs_200 >= 8)
recov = (E.depth_below <= -10) | (E.off_52w_high <= -15)
weak = (E.depth_below > -5) & (E.slope50_10d < 1.9) & (E.px_vs_200 < 8)
rep("TAG strong                 ", strong)
rep("TAG recovery               ", recov)
rep("TAG strong+recovery        ", strong & recov)
rep("TAG weak                   ", weak)
rep("no tag                     ", ~strong & ~recov & ~weak)
