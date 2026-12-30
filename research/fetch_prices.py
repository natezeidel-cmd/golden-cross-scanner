import json, sys, pandas as pd, yfinance as yf
u = json.load(open("data/universe.json"))
t = set(u["S&P 500"]) | set(u["Nasdaq-100"]) | {k + ("" if k.endswith(".TO") else "") for k in u["TSX 60"]}
t = sorted(t | {"SPY", "SNOW", "PG"})
print(len(t))
frames = {}
for i in range(0, len(t), 100):
    chunk = t[i:i+100]
    d = yf.download(chunk, period="10y", interval="1d", group_by="ticker", auto_adjust=False, threads=True, progress=False)
    for k in chunk:
        try:
            x = d[k][["Close", "Adj Close", "Volume"]].dropna(subset=["Close"])
            if len(x) > 300: frames[k] = x
        except KeyError: pass
    print(i, len(frames), flush=True)
import os; os.makedirs("research/out", exist_ok=True)
pd.concat(frames, names=["ticker", "date"]).to_parquet("research/out/prices.parquet")
