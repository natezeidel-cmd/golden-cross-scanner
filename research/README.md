# What makes a golden cross "pop"? (10-year study)

Run from the repo root: `python research/fetch_prices.py && python research/build_events.py && python research/feature_quintiles.py && python research/filters.py` (needs `pyarrow`).

**Data:** daily prices, Dec 2016 – Dec 2026, for 572 current S&P 500, Nasdaq-100 and TSX 60 members (plus SNOW, PG).
3,850 golden crosses (50-day SMA crossing above the 200-day); 3,581 have six months of follow-up.
"Pop" = beat the S&P 500 (SPY) by 20+ percentage points over the next 6 months (126 trading days).
Each finding was checked separately in 2017–2021 and 2022–2026.

## Headline: a golden cross alone has no edge over the index
Median 6-month return vs SPY: **−2.0 points**; 46% beat SPY; 15% popped; 14% flopped (lagged by 20+); 14% fell back below within 40 trading days.
It worked better in 2017–21 (median +1.2) than in 2022–26 (−4.7), when a few mega-caps carried the index.

## What held up in both halves
| Trait at the cross | Effect |
|---|---|
| **Strong**: 50-day up ≥2.7% in 10 days, or price ≥8% above the 200-day | False crosses drop from 14% to **4%** (1–5% in each half). Returns about the same as average. |
| **Recovery**: 50-day had sunk ≥10% below the 200-day, or price ≥15% under its 52-week high | Pop rate **21%** vs 15% (25% / 17% by half), but flop rate also rises (16%). Bigger moves both ways. |
| High recent volatility (top fifth, >37% annualised) | Pop rate 28% — the same "bigger movers" effect. |
| **Weak**: shallow dip (>−5%), flat 50-day, price near the 200-day | **29%** false crosses; pop rate 10%. |
| S&P 500 above its own 200-day | Slightly better (median −1.5 vs −4.1). |

## What did *not* help
- **Volume surge** at the cross (≥1.2× normal): no better, slightly worse.
- **RSI**: no relationship.
- No combination beat SPY in *both* halves; every filter that looked good in 2017–21 had a negative median in 2022–26.

## The examples
- **Snowflake (SNOW)**: Dec 2024 cross came after the 50-day sat 24% below the 200-day (Recovery) → +23% in 6 months, +24 vs SPY. Its Dec 2023 cross had only a 2% dip (Weak-type) → −29%.
- **Procter & Gamble (PG)**: a low-volatility stock; 11 crosses, mostly shallow. The one that worked best (Sep 2018, +26% in 6 months) followed a 12% dip — the Recovery pattern.

Caveats: current index members only (survivorship bias flatters returns); 10 years is one market history; past patterns may not repeat. Not investment advice.
