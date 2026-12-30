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

## Follow-up: entries, exits and filters (`improve.py`)
105 combinations, each trade measured against the S&P 500 over the same days after 0.2% round-trip costs,
in 2017–21 and 2022–26 separately (`python research/improve.py`, or run the *Research* workflow).

- Entries: cross day · after the cross holds 3 days · first pullback to the 50-day within 30 days.
- Exits: hold 6 months · death cross · close below the 50-day · trailing stop of 3× the daily range ·
  trailing stop plus a 40-day time stop.
- Filters: none · beating the S&P over 3 months · S&P above its 200-day · both · not Weak · Strong ·
  Strong and beating the S&P.

**No combination beat the S&P on a typical (median) trade in both halves.** What held up in both:

| Finding | 2017–21 | 2022–26 |
|---|---|---|
| Hold to the death cross, Strong + beating the S&P ("Best setup") | avg +5.1 pts/trade, 43% beat S&P, ~180 days | avg +6.6, 33% beat, ~158 days |
| Hold to the death cross, all crosses | avg +3.1, 41% | avg +2.8, 30% |
| Trailing stop (3× daily range), Strong + beating the S&P | avg +0.1, 36% | avg −0.2, 35% |
| Sell on a close below the 50-day, all crosses | avg +0.5, 36% | avg +0.4, 34% |
| Pullback-to-50-day entry, death-cross exit, all crosses | avg +1.8, 37% | avg +0.1, 28% |

- **Exits matter most.** Letting trades run to the death cross produced a positive average in both
  halves; every tight exit gave the edge away.
- The edge is **a few big winners** paying for many small losers (median trade negative), the classic
  trend-following profile. It needs small positions, wide stops and patience.
- **Strong + beating the S&P** was the best filter in both halves. Waiting 3 days didn't help; buying the
  pullback was worse.
- Survivorship bias inflates averages driven by big winners more than medians, so treat the averages as
  optimistic.

## Follow-up: taking profit at a target
Same test, Best setup crosses (Strong + beating the S&P), bought on the cross day; per trade vs the S&P after costs.

| Exit | 2017–21 avg | beat S&P | 2022–26 avg | beat S&P |
|---|---|---|---|---|
| **Hold all to the death cross** | **+5.1** | 43% | **+6.6** | 33% |
| Sell all at +10% (else death cross) | −0.7 | 66% | −1.4 | 59% |
| Sell all at +15% | −0.1 | 61% | −1.5 | 53% |
| Sell all at +20% | +0.6 | 57% | −1.5 | 49% |
| Sell all at +30% | +1.4 | 51% | −2.1 | 40% |
| Half at +10%, rest to the death cross | +2.2 | 51% | +2.2 | 38% |
| Half at +20%, rest to the death cross | +2.9 | 51% | +2.2 | 41% |
| Half at +30%, rest to the death cross | +3.2 | 49% | +2.1 | 38% |

Taking profit wins more often (up to two trades in three) but **loses money against the S&P on average**,
because the occasional stock that keeps running for months is what pays for the rest. Selling half is a
middle ground: about half the profit of holding, with a better hit rate.
