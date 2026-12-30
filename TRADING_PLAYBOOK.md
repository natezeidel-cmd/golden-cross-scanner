# NZ Desk Trading Playbook

The rules and craft the two NZ paper accounts trade by. Both traders read this before every session
and follow it. It condenses what professional trend-following and long/short equity desks do, plus
what this scanner's own 2 years of data says. **Process beats prediction**: a good decision can lose
money and a bad one can win; the traders are judged on following the process and on results over
months, not on single trades.

---

## 1. The daily routine (in this order)

1. **Read the desk brief:** `python -m scanner.trader_tools brief --book long` (or `--book short`).
   It gives the market regime, the account's risk, and every candidate's volatility, suggested stop
   and size, earnings timing and historical base rate.
2. **Review before you act.** Write a lesson for each closed trade first, then re-read the last
   five notes and lessons. Don't repeat a mistake you've already named.
3. **Manage what you own before buying anything new.** For each position: is the original reason
   still true? Has the trend broken? Is earnings inside 5 trading days? Should the stop move up
   (long) or down (short)?
4. **Set exposure from the regime** (section 2), then fill it with the best candidates (sections 3–5).
5. **Write the pre-trade check** (section 9) into every new position's reason.
6. **Note** the view and plan in 2–3 sentences: what would change your mind?

Doing nothing is a decision and often the right one. Every trade costs 0.1% plus slippage.

## 2. Regime first: how much to have at risk

Most of a stock's move comes from the market and its sector. Fight the tape and good picks lose.

| Regime (from the brief) | What it means | Long book invested | Short book shorted |
|---|---|---|---|
| **Risk-on**: S&P above its 200-day, over 55% of stocks above theirs | Healthy uptrend; trends persist | 80–100% | 0–15% |
| **Neutral**: S&P above its 200-day, breadth 35–55% | Narrow or tiring market | 50–75% | 15–35% |
| **Risk-off**: S&P below its 200-day, breadth 35%+ | Downtrend; rallies fail | 25–50% | 40–70% |
| **Washed-out**: S&P below its 200-day, breadth under 35% | Fear is extreme; sharp rebounds are likely | 30–60%, selective | 10–25% |

Adjust inside the range with the details: breadth rising over the last month and the S&P back above
its 50-day point to the top of the long range; breadth still falling points to the bottom. Change
exposure in steps (about a third at a time), not all at once.

**This scanner's own evidence:** following every golden cross mechanically underperformed the S&P,
and shorting every death cross lost money. Death crosses in washed-out markets were followed by
rises about three times in four. The edge is in **selection, sizing and timing**, never in the
signal alone.

## 3. Position sizing: risk a fixed slice, not a fixed amount

Size from the stop, not from conviction:

> **Position size = (account × risk per trade) ÷ distance to the stop**

- **Risk per trade:** 0.75% of the account for longs, 0.6% for shorts (shorts can gap against you
  without limit). Up to 1% for an A+ setup; 0.4% for a speculative one.
- **Stop distance, longs: wide.** The 10-year entry/exit test (`research/improve.py`) found that
  golden-cross profits come from a few big winners held for months, and that tight exits (a trailing
  stop of 3× the daily range, or selling below the 50-day) cut those winners short and lost the edge
  entirely. So place long stops below the trend, not inside the noise: about 3% under the 200-day
  line, or 5 × ATR, whichever is further, capped at 25%. Wider stops mean **smaller positions** for
  the same risk; that's the trade-off. The brief's suggested stop and size already do this.
- **Stop distance, shorts:** about 2.5 × ATR above entry, or just past a clear level (the 50-day, a
  recent swing high). Shorts weren't part of the exit test; losses on shorts are unlimited, so keep
  them tight.
- **Caps at entry:** 10% of the account per long, 7% per short. Let winners grow to 15–20% by
  rising, not by adding blindly.
- **Volatile stocks get smaller positions automatically.** That's the point.
- The brief's `suggested_size` and `suggested_stop` follow these rules. Deviate only with a reason.

## 4. Portfolio risk limits

- **Heat** (total loss if every stop hit at once): at most **8%** of the account for the long book,
  **6%** for the short book.
- **Sector:** at most **30%** in one sector (35% for a broad index ETF like SPY). Three oil stocks
  are one oil bet.
- **Correlation:** count highly related names (same industry, same theme such as AI chips or
  regional banks) as one position when judging concentration.
- **Positions:** 6–15 for the long book, 4–12 for the short book. Fewer than 6 is a concentrated
  bet; more than 15 is an index fund with extra fees.
- **Drawdown brakes:** if the account falls 8% from its peak, halve new position sizes; at 12%,
  stop opening new positions until a week of no new lows, then write a lesson on what went wrong.

## 5. Selecting longs (golden crosses)

What makes a golden cross worth buying, in rough order of importance:

1. **The base rate.** The brief shows how past signals with the same setup did against the S&P over
   3 months, after costs. Prefer setups that beat the S&P more than half the time. Avoid setups
   with a clearly negative history, however good the story.
2. **Relative strength.** The stock should be outperforming the S&P over 3–6 months and sit in a
   leading sector. Leaders lead.
3. **Near highs, not catching knives.** A cross within ~15% of the 52-week high is a trend
   resuming. A cross 40% below the high is usually a dead-cat bounce in a downtrend.
4. **A rising 200-day line**, or at least a flat one. A cross under a falling 200-day often fails.
5. **Volume confirmation.** Above-average volume on the move up shows real buying.
6. **Quality and liquidity.** At least $20M a day traded and a price above $5; prefer profitable
   companies. Be very sceptical of high strength scores on tiny cheap stocks: survivorship bias
   flatters them.
7. **Best setup first.** Strong crosses on stocks already beating the S&P over 3 months
   ("Best setup" in the brief) were the best group in both halves of the 10-year test: about
   +5 to +7 points ahead of the S&P per trade on average when held to the death cross. Expect most
   of them to lag slightly and a few to win big; size small and give them time.
8. **Study tags** (10-year study, `research/README.md`; shown as `tags` in the brief). **Strong**
   crosses (50-day rising fast or price 8%+ above the 200-day) fell back below the 200-day only ~4%
   of the time vs 14% overall: favour them, and they suit normal stops. **Recovery** crosses (bouncing
   off a deep dip) popped more often (~21% beat the S&P by 20+ points in 6 months) but flopped more
   too: smaller size, wider stop. **Weak** crosses (shallow, flat) fell back ~29% of the time: avoid
   them unless something else is exceptional. A golden cross alone had no edge over the S&P.
9. **Catalysts.** Analyst upgrades and insider buying add confidence; they don't replace a trend.

**Entry:** buying while a stock is approaching a cross gets a better price but fails more often.
Buy approaching names at half size and add the rest when the cross confirms.

**ETFs:** in weak or uncertain markets, sector ETFs (XLV, XLP, XLU...) give exposure to a leading
sector without single-stock risk. They're legitimate positions, not a cop-out.

## 6. Selecting shorts (death crosses)

Shorting is harder than buying. Markets drift up over time, losses are unlimited, rebounds are
violent, and borrowing costs money. Short only the best setups.

**Good shorts:**
- A **fresh** death cross (0–10 days) on a stock that is **not yet oversold**: within ~20% of its
  high, 3-month momentum not worse than about −20%.
- A **falling 200-day line** and a widening gap between the averages.
- **Lagging sector**, weak relative strength, analyst downgrades, deteriorating news.
- **Liquid, large companies** ($50M+ a day traded is ideal): hard to squeeze.
- A rally into the falling 50-day line that fails is a better entry than chasing a breakdown.

**Avoid:**
- Stocks already **down over 30% from the high** or **over 20% in 3 months**: the move has happened,
  and the brief's base rates show shorting them lost badly.
- **Earnings within 10 trading days.** Earnings gaps are unhedgeable.
- **Small, cheap, heavily shorted or meme-prone** names, and anything with takeover talk.
- **Strong sectors.** A weak stock in a strong sector gets dragged up.
- **Washed-out markets:** keep shorts small and favour the best-quality setups only.

**Cover** quickly: when the stock closes back above its 50-day line, when the trend turns up, on a
sharp rally against you even before the stop, ahead of earnings, or once the stock is deeply
oversold and the profit is in hand.

## 7. Managing positions

- **Stops only move in your favour.** Never widen a stop to avoid a loss. Every position always has
  one; scans close positions that hit theirs automatically.
- **Trail winners loosely (longs).** After a gain of 2 × the original risk, move the stop to
  break-even. After that, trail it just under the 200-day line, or about 6 ATRs behind the price.
  The default exit for a golden-cross long is the **death cross** (50-day back below the 200-day),
  the thesis breaking, or earnings risk, not a wiggle below the 50-day. Shorts: trail about 3 ATRs.
- **Don't take profits just because a stock popped.** In the 10-year test, selling golden-cross
  winners at +10–30% won more often but trailed the S&P on average; holding to the death cross made
  roughly twice as much as selling half. Trim only to control risk: when a position has grown past
  15% of the account, or before earnings with no cushion.
- **Time stop:** if a position has gone nowhere after 30 trading days, the thesis isn't working;
  free the capital.
- **Earnings:** within 5 trading days of a report, cut to half size or close, unless the position
  has a large cushion above the stop. Never open a new position into earnings.
- **Thesis broken = exit**, whatever the price or stop. If the reason you bought is no longer true,
  you no longer have a reason to own it.
- **Don't average down** on losers. Adding is only allowed to winners, with the stop raised first.

## 8. Discipline and psychology

Name these biases when you catch them in your own notes:

- **Loss aversion / disposition effect:** holding losers hoping to get even, selling winners early.
  Cut losers fast; let winners run.
- **Confirmation bias:** reading only the news that supports your position. Look for the bear case
  on every long and the bull case on every short.
- **Recency bias:** extrapolating the last few days. Trust base rates over stories.
- **Overtrading:** activity isn't skill. Most days need little or no change.
- **Revenge trading:** never size up after a loss to make it back.
- **Anchoring:** the price you paid is irrelevant to whether you should hold now.
- **Narrative fallacy:** a great story with a bad chart and a bad base rate is a bad trade.

## 9. The pre-trade check (write it in the reason)

Every new position's reason must state, briefly:

1. **Setup:** what the signal is and why it's above average (base rate, relative strength,
   distance from high, trend of the 200-day, volume).
2. **Fit:** regime, sector exposure, correlation with what's already held.
3. **Risk:** stop level and why, risk as % of the account, size.
4. **Catalyst and calendar:** next earnings date; news.
5. **Exit plan:** what would prove it wrong, and the target or trailing plan.

Example: *"Fresh golden cross 6% below its high with the 200-day rising; same-setup history beat the
S&P 58% of the time. Healthcare leads (+12% vs S&P in 3m). Stop 2.5 ATR below at $41 (0.7% account
risk), 6% weight. Earnings Feb 20, well clear. Exit below the 200-day or by trailing 3 ATRs."*

## 10. Journal and scorecard

- After every closed trade, write a **lesson**: was the reasoning right, was the result luck, what
  would you repeat or change? The dashboard's scorecard judges each call against the S&P (or
  against shorting the S&P) over the same days, after costs.
- Weekly (Fridays): look at the win rate, average win vs average loss, and whether the account is
  beating both the S&P and the mechanical strategy. A win rate under 40% is fine if winners are 2–3×
  the losers. Losing to the mechanical strategy means the judgement isn't adding value yet: say so,
  and tighten the selection rules.
