# Breadth-Adaptive Beta-Plus Hourly Solana Bot

[![make.fun · u-anhtan7d123-hourly-solana-trading-3554cf3e](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-3554cf3e.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-3554cf3e)
[![rank](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-3554cf3e/ryukaa853/u-anhtan7d123-hourly-solana-trading-3554cf3e/rank.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-3554cf3e/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-3554cf3e)
[![reward](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-3554cf3e/ryukaa853/u-anhtan7d123-hourly-solana-trading-3554cf3e/reward.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-3554cf3e)

Entry for the [Hourly Solana Trading Bot Challenge (Dec 23)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-3554cf3e)
on make.fun: bars-replay/v1, seven Solana assets (FARTCOIN, JITOSOL, POPCAT,
RAY, SOL, WETH, WIF), hourly bars, long only, ranked by net PnL on the unseen
final 72-hour window, with a placement prize requiring beating buy-and-hold.
Paper trading only — no real funds, keys, or network calls.

## Strategy

Exposure timing dominates selection over three days, and the ranking is by
absolute PnL, so this bot keeps high default beta and only leaves the market
on a decisive cross-sectional signal:

- Starts 80% invested, equal weight (or signal-weighted if warm-up bars
  already give it history).
- From bar 5, every 6 bars, scores each symbol by volatility-normalised
  6h/18h momentum, with small breakout and capitulation-bounce bonuses.
- Target exposure = 80% + 0.5 × median score + breadth adjustment, clamped
  to 5%–97%. Decisive median (|score| > 0.5): move all the way in one step;
  neutral: move 40% of the way. Changes under 2.5% of equity are ignored.
- Composition is a gentle softmax tilt toward stronger scores, capped per
  symbol under the harness max weight; hard top-k rotation churned away its
  edge in trials.
- Drawdown brake: equity >6% below peak with negative median momentum halves
  the target exposure. No new exposure after bar 64; unfilled buy gaps queue
  to the next bar (sell proceeds cannot fund same-reply buys).

Deterministic: no clock, no randomness, no network. `main.ts` plus the kit's
vendored `vendor/makefun-bars.ts` shim, unchanged.

## Local measurement (honest)

No dev bars were used for tuning. Variants were scored on synthetic 72-bar
paths (correlated factor, regime-switching drift, vol clustering, jumps;
15 bps/side + notional-scaled impact; equal-weight buy-and-hold baseline),
300 paths per cell — see [`candidates/measurements.md`](candidates/measurements.md):

| dynamics | drift/h | mean PnL | mean excess vs B&H | beat B&H |
|---|---|---|---|---|
| momentum | −0.15% | −466 | +871 | 79% |
| momentum | 0% | +281 | +30 | 40% |
| momentum | +0.15% | +1,651 | −309 | 21% |
| no momentum | 0% | +130 | +140 | 52% |
| mean-reverting | 0% | −144 | −129 | 31% |

Caveats, plainly: in a strong 3-day rally this bot trails buy-and-hold
(signal lag, costs, <100% exposure) even while making money; in flat/down
tapes it has a wide measured margin; a strongly mean-reverting tape hurts
the momentum tilt. Synthetic paths are a robustness check, not a forecast.
Protocol test: 82 synthetic batches (10 warm-up + 72 scored) answered twice,
byte-identical replies.
