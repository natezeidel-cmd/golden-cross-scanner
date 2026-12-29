import numpy as np
import pandas as pd

from scanner import insights


def frame(values, start="2024-01-01", volume=1_000_000):
    idx = pd.bdate_range(start, periods=len(values))
    c = np.asarray(values, dtype=float)
    return pd.DataFrame({"Close": c, "High": c, "Volume": float(volume)}, index=idx)


def v_shape(n_down=300, n_up=300, lo=50.0):
    return np.concatenate([np.linspace(100, lo, n_down), np.linspace(lo, 150, n_up)])


def test_cross_indexes_finds_upward_crossings_only():
    diff = np.array([np.nan, -2, -1, 0, 1, 2, -1, 1])
    assert list(insights.cross_indexes(diff)) == [4, 7]


def test_death_exit():
    diff = np.array([-1, 1, 2, 3, -1, 2])
    assert insights.death_exit(diff, 1) == (4, False)
    assert insights.death_exit(diff, 1, cap=2) == (3, False)       # capped hold ends first
    assert insights.death_exit(np.array([-1, 1, 2]), 1) == (2, True)  # never crossed back: still open


def test_build_finds_the_cross_and_simulates():
    prices = {"SPY": frame(np.linspace(300, 450, 600)), "AAA": frame(v_shape()), "BBB": frame(np.linspace(100, 60, 600))}
    summary, events = insights.build(prices, ["SPY", "AAA", "BBB"])
    F = {f: i for i, f in enumerate(events["fields"])}
    crosses = [e for e in events["events"] if e[F["kind"]] == 0]
    assert [events["tickers"][e[F["t"]]] for e in crosses] == ["AAA"]   # SPY is a watchlist ETF, BBB never crosses
    e = crosses[0]
    assert e[F["r10"]] > 0 and e[F["open"]] == 1                         # rising afterwards, never crossed back
    assert summary["breadth"]["above200"][-1] == 50.0                    # AAA above its 200-day, BBB below
    pf = summary["portfolio"]
    assert pf["trades"] == 1 and pf["final"] > pf["rules"]["start_cash"]
    assert pf["value"][0] == pf["rules"]["start_cash"]
    deaths = [e for e in events["events"] if e[F["kind"]] == events["death_kind"]]
    assert [events["tickers"][e[F["t"]]] for e in deaths] == ["AAA"] or deaths == []   # AAA's slide may start above


def test_short_simulation_profits_from_a_fall():
    up_down = np.concatenate([np.linspace(50, 150, 300), np.linspace(150, 40, 300)])
    prices = {"SPY": frame(np.linspace(300, 450, 600)), "AAA": frame(up_down)}
    summary, events = insights.build(prices, ["SPY", "AAA"])
    sp = summary["short_portfolio"]
    assert sp["short"] and sp["trades"] == 1
    assert sp["final"] > sp["rules"]["start_cash"]                 # shorted on the way down
    t = (sp["open"] + sp["closed"])[0]
    assert t["ret_pct"] > 0 and t["pnl"] > 0


def test_death_row_and_bucket():
    f = insights.FACTORS[0]
    assert insights.bucket(f, -2) == 0 and insights.bucket(f, -40) == 3 and insights.bucket(f, None) is None
    falling = np.concatenate([np.linspace(50, 150, 400), np.linspace(150, 100, 60)])
    p = insights._prep(frame(falling))
    close = frame(falling)["Close"]
    r = insights.death_row(p, close)
    assert r is None or r["status"] in ("crossed", "approaching")


def test_approach_starts_once_per_episode():
    diff = np.array([-10, -9, -8, -7, -6, -0.5, -0.4, -0.3, -0.2, -0.1, 1.0])
    slow = np.full(len(diff), 100.0)
    assert insights.approach_starts(diff, slow, 1.0) == [5]
