from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from scanner import signals
from scanner.main import SCHEDULES, decide_slot, ET


def series(values):
    idx = pd.bdate_range("2025-01-01", periods=len(values))
    return pd.Series(values, index=idx, dtype=float)


def make_cross_at(days_ago):
    """Long decline then a rally; trim so the 50/200 cross lands `days_ago` bars from the end."""
    vals = np.concatenate([np.linspace(100, 60, 220), np.linspace(60, 140, 200)])
    s = series(vals)
    diff = (s.rolling(50).mean() - s.rolling(200).mean()).dropna()
    cross_pos = next(i for i in range(1, len(diff)) if diff.iloc[i - 1] <= 0 < diff.iloc[i])
    end = s.index.get_loc(diff.index[cross_pos]) + days_ago + 1
    return s.iloc[:end]


@pytest.mark.parametrize("days_ago", [0, 2, 5])
def test_recent_cross(days_ago):
    r = signals.analyze(make_cross_at(days_ago))
    assert r["status"] == "crossed"
    assert r["days_since_cross"] == days_ago


def test_old_cross_not_reported():
    assert signals.analyze(make_cross_at(6))["status"] is None


def test_approaching():
    s = make_cross_at(0)
    # Walk back until the gap is negative but within 1%.
    for cut in range(1, 60):
        r = signals.analyze(s.iloc[:-cut])
        if r["gap_pct"] < 0 and abs(r["gap_pct"]) <= 1.0:
            assert r["status"] == "approaching"
            assert r["est_days_to_cross"] > 0
            return
    pytest.fail("never found an approaching window")


def test_widening_gap_is_not_approaching():
    # Steady decline: fast MA below slow and moving away.
    s = series(np.linspace(100, 99, 300))
    s.iloc[-60:] = np.linspace(99, 98.5, 60)
    r = signals.analyze(s)
    assert r["status"] is None


def test_too_short():
    assert signals.analyze(series(np.arange(100))) is None


def test_slots_follow_dst():
    summer = datetime(2026, 7, 15, 8, 40, tzinfo=ET)
    winter = datetime(2026, 12, 15, 8, 40, tzinfo=ET)
    assert decide_slot(summer, "40 12 * * 1-5", False) == "pre-open"
    assert decide_slot(summer, "40 13 * * 1-5", False) is None
    assert decide_slot(winter, "40 13 * * 1-5", False) == "pre-open"
    assert decide_slot(winter, "40 12 * * 1-5", False) is None
    assert decide_slot(winter, "", False) == "manual"


def test_workflow_crons_match_script():
    import re
    from pathlib import Path
    yml = (Path(__file__).parent.parent / ".github/workflows/scan.yml").read_text()
    assert set(re.findall(r'cron: "([^"]+)"', yml)) == set(SCHEDULES)


def test_name_matching():
    from scanner.universe import _match_names
    pool = {"AAPL": "Apple Inc.", "APLE": "Apple Hospitality REIT, Inc. Common Shares",
            "DIS": "The Walt Disney Company", "AMD": "Advanced Micro Devices, Inc. - Common Stock",
            "GOOGL": "Alphabet Inc. - Class A Common Stock", "GOOG": "Alphabet Inc. - Class C Capital Stock"}
    m = _match_names(["Apple", "Disney", "AMD", "Alphabet"], pool)
    assert set(m) == {"AAPL", "DIS", "AMD", "GOOGL", "GOOG"}


def test_traits_tags():
    import numpy as np, pandas as pd
    from scanner import signals
    idx = pd.bdate_range("2024-01-01", periods=400)
    # deep slump then sharp recovery: should be tagged Recovery and Strong once it crosses
    p = pd.Series(np.concatenate([np.linspace(100, 60, 250), np.linspace(60, 120, 150)]), idx)
    diff = p.rolling(50).mean() - p.rolling(200).mean()
    cross = int(np.where((diff > 0) & (diff.shift(1) <= 0))[0][0])
    r = signals.analyze(p.iloc[:cross + 3])
    assert r["status"] == "crossed"
    assert r is not None and r["depth_below"] < -10
    assert "Recovery" in r["tags"] and "Strong" in r["tags"]
    assert "Weak" not in r["tags"]


def test_best_setup_needs_strong_and_beating_spy():
    import numpy as np, pandas as pd
    from scanner import signals
    idx = pd.bdate_range("2024-01-01", periods=300)
    stock = pd.Series(np.linspace(50, 100, 300), idx)
    spy = pd.Series(np.linspace(100, 110, 300), idx)
    r = signals.leader(stock, spy, ["Strong"])
    assert r["rs_3m"] > 0 and r["best_setup"] is True
    assert signals.leader(stock, spy, ["Recovery"])["best_setup"] is False
    assert signals.leader(spy, stock, ["Strong"])["best_setup"] is False
