# Swing-dip buyer — BTC race (btc-race-24h-20261201-0200)

[![make.fun](https://make.fun/badge/btc-race-24h-20261201-0200.svg)](https://make.fun/competitions/btc-race-24h-20261201-0200)
[![rank](https://make.fun/badge/btc-race-24h-20261201-0200/Abkhas/btc-race-0200-entry/rank.svg)](https://make.fun/competitions/btc-race-24h-20261201-0200)
[![reward](https://make.fun/badge/btc-race-24h-20261201-0200/Abkhas/btc-race-0200-entry/reward.svg)](https://make.fun/competitions/btc-race-24h-20261201-0200)

A bot that trades cbBTC/USDC minute by minute on the make.fun bars replay.
Long only, one open position, full size. It buys sharp 1-hour dips and
sells the bounce as momentum exhausts.

## Strategy

- **Entry (flat only):** the latest close is at least 1.10% below the
  highest close of the 50 bars before it, and at least 60 bars have passed
  since the last exit. Buy with the whole cash balance.
- **Exit (holding, whole position):** sell when RSI(14) reaches 76, or the
  position falls 1.5% below its cost, or — once it is 1.5% over cost — it
  gives back 0.5% from its peak since entry.
- One order per reply at most; every order caps slippage at 100 bps.
- Deterministic: integer money math, float64 indicators, no clock, no
  environment, no randomness, no network. The protocol
  (agent-fun/bars-replay/v1) is implemented directly in `main.py`.

## Why this shape

The dev window (1,440 bars, BTC -0.76% over the day, 7 bps of noise a
minute) is a choppy, slightly falling market with sixteen 0.8-2.5% swings.
Every trend-following baseline loses on it (EMA-cross -$73.42, ADX -$71.33,
momentum -$13.13, buy-and-hold -$11.56): breakouts fire into reversals and
pay the ~26 bps round-trip cost. Buying the dip is the only family that
makes money, and the RSI exit is what makes it work — the same entries
without it lose -$16.92. A tight trailing stop is poison here (the 1-minute
noise trips it on every bounce), so the only other exits are a wide -1.5%
hard stop and a trailing exit that arms only at +1.5% over cost.

## Dev results (local grade, `grade-local --driver process`, run twice)

- Net PnL: **+$20.66** (grade-local: $20.657275)
- Trades: 8 (4 round trips, all winners, win rate 1.00)
- Max drawdown: 1.22%
- Sharpe: 0.035 (per-hour, not annualized — the harness convention)
- Fees paid: $3.24; PnL at double fees: +$17.41 (still positive)
- Constraints: compliant (trades ≥ 1, drawdown ≤ 25%)
- Determinism: two grade-local runs byte-identical
  (`action_log_sha256 d646fcf3a5adaeedc0b4a4c09383be0dbd808f199f61365292895289d47a0ba3`)

Trades on the dev window (fills at the next bar's open):

| bar | time | side | price | amount |
|-----|------|------|-------|--------|
| 609 | 10:09 | buy  | $59,148.18 | $1,000.00 |
| 652 | 10:52 | sell | $59,556.07 | $1,006.09 |
| 727 | 12:07 | buy  | $59,070.41 | $1,006.09 |
| 752 | 12:32 | sell | $59,376.26 | $1,010.49 |
| 812 | 13:32 | buy  | $58,581.57 | $1,010.49 |
| 916 | 15:16 | sell | $59,168.43 | $1,019.80 |
| 993 | 16:33 | buy  | $58,412.78 | $1,019.80 |
| 1146 | 19:06 | sell | $58,508.90 | $1,020.66 |

Walk-forward (6-hour blocks): $0.00 / +$6.09 / +$6.83 / +$7.74.
12-hour slices (fresh start each): +$6.1 / +$34.1 / +$14.5. The
parameters sit on a plateau, not a spike: dips of 1.00-1.15%, lookbacks
of 40-60 bars, RSI exits of 74-79 all clear +$16-22 with the same four
trades.

## Honest weaknesses

- The edge is four trades on one day. If the race window has fewer
  1%+ dips, the bot may trade 0-2 times (the 0-trades failure mode of
  our earlier entries) — though a single dip + bounce is worth ~$4-9.
- The RSI exit has a cliff at 80: one dev trade's bounce peaked at
  RSI 79.x, and at a threshold of 80 that trade rides to its -1.5%
  stop (-$18.63). The chosen 76 sits mid-plateau (74-79 all work), and
  the -1.5% stop bounds any single trade's loss near $15-19, but the
  exit is still threshold-sensitive.
- No trades in the first 6 hours of the dev window (the first dip
  signal fires at bar 609) — the bot is idle for a third of the day if
  the market trends quietly.
- It is long-only and full-size: a sharp down-leg right after entry is
  a -$15 trade, and it cannot profit from a falling market.

## Files

- `main.py` — the bot (Python 3.13, standard library only)
- `LICENSE` — MIT
- `README.md` — this file
