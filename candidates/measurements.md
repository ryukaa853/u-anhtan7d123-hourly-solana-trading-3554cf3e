# Measurements (local, this build session)

Setup: bars-replay/v1, 7 symbols, hourly, long only, final = unseen 72-bar
window ranked by net PnL, prize requires beating buy-and-hold. No dev bars
were available to this build (kit CLI not run), so tuning used synthetic
72-bar paths only: common factor with regime-switching drift, idiosyncratic
vols 0.6–1.6%/h, vol clustering, jumps, optional return persistence or mean
reversion. Costs 15 bps/side + impact 40 bps × notional/capital. Baseline:
equal-weight buy-and-hold, same costs. Raw logs: trials1–3.txt,
final_check.txt, protocol_test.txt; simulator: research.py.

Findings:
- Decisive exposure switching is the big lever: removing it dropped mean
  excess from ~+140 to ~+25 (trials1, no-decisive vs base).
- Hard concentration / fast rotation / 6h-only momentum all churned:
  concentrated, fast (58–85 trades) and mom6only variants were worse than
  gentle tilts; equal-tilt beat concentrated.
- High default beta wins on absolute PnL (the ranking column): bh-plus
  (80% start, 80–85% base, decisive full step, 6-bar rebalance) had the
  best mean PnL and excess across momentum, no-momentum and
  strong-momentum dynamics (trials2–3); cash-heavy variants protected
  downside but surrendered too much upside to rank first in a rally.
- Chosen parameters are mid-grid (base 80%, deadband 2.5%), not the
  optimum of any single scenario. Final check, 300 paths/cell: momentum
  dynamics mean excess +871/−309 at −0.15%/+0.15% hourly drift, beat-B&H
  79%/21%, mean max drawdown 5.9–8.8%, ~36–43 trades; no-momentum flat
  excess +140, beat 52%; mean-reverting flat excess −129, beat 31%
  (the known failure mode).
- Protocol: synthetic hello + 10 warm-up + 72 batches through the vendored
  shim twice → byte-identical replies (static account in the driver, so
  order count there is not a trade count).

Caveat: synthetic dynamics are assumptions, not the final tape. In a strong
rally this entry likely makes money but trails buy-and-hold; its edge is
downside/flat-tape protection plus near-full upside participation.
