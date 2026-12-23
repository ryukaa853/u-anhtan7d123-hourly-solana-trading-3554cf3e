// SPDX-License-Identifier: MIT
// Breadth-Adaptive Beta-Plus — hourly Solana bars (bars-replay/v1).
//
// Design (chosen on synthetic multi-regime paths, see candidates/):
// the 72-bar final is ranked by net PnL and must beat buy-and-hold, so the
// bot keeps high default beta (80% exposure) to stay in rallies, but cuts
// exposure hard and fast when the cross-sectional median momentum score is
// decisively negative, and pushes to 97% when it is decisively positive.
// Composition is a gentle softmax tilt by volatility-normalised 6h/18h
// momentum (plus small breakout / capitulation-bounce bonuses), capped per
// symbol; hard top-k rotation churned away its edge in trials. Rebalances
// every 6 bars from bar 5, moves 40% of the way in neutral regimes and all
// the way on a decisive signal, ignores changes under 2.5% of equity, and
// stops adding exposure after bar 64. A drawdown brake halves the target
// exposure when equity is >6% below its peak and momentum is negative.
//
// Deterministic: no clock, no randomness, no network, fixed iteration order.

import { runBars, type BarsState, type Batch, type OrderInput } from './vendor/makefun-bars.ts';

const P = {
  startExposure: 0.8,
  baseExposure: 0.8,
  minExposure: 0.05,
  maxExposure: 0.97,
  medianGain: 0.5,
  breadthGain: 0.25,
  decisive: 0.5,
  neutralStep: 0.4,
  deadband: 0.025,
  tilt: 0.4,
  firstSignalBar: 5,
  rebalanceEvery: 6,
  lastBuyBar: 64,
  drawdownBrake: 0.06,
  slippageBps: 300,
} as const;

const closes = new Map<string, number[]>();
let desired = new Map<string, number>(); // target weight per symbol
let peakEquity = 0;

function record(state: BarsState, batch: Batch): void {
  for (const bar of batch.bars) {
    const scale = state.symbols.get(bar.symbol)?.price_scale ?? 0;
    const px = Number(BigInt(bar.c)) / 10 ** scale;
    let h = closes.get(bar.symbol);
    if (!h) { h = []; closes.set(bar.symbol, h); }
    h.push(px);
    if (h.length > 64) h.shift();
  }
}

function score(symbol: string): number | null {
  const h = closes.get(symbol);
  if (!h || h.length < 7) return null;
  const last = h[h.length - 1]!;
  const mom = (k: number): number =>
    h.length > k ? Math.log(last / h[h.length - 1 - k]!) : 0;
  const window = h.slice(-19);
  const rets: number[] = [];
  for (let i = 1; i < window.length; i++) rets.push(Math.log(window[i]! / window[i - 1]!));
  const mean = rets.reduce((a, b) => a + b, 0) / Math.max(1, rets.length);
  const variance = rets.reduce((a, b) => a + (b - mean) ** 2, 0) / Math.max(1, rets.length);
  const vol = Math.max(Math.sqrt(variance), 0.003);
  let s = (0.65 * mom(6) + 0.35 * mom(18)) / (vol * Math.sqrt(6));
  const recent = h.slice(-12);
  if (last >= Math.max(...recent) * 0.999) s += 0.15; // breakout
  if (last <= Math.min(...recent) * 1.001 && mom(3) > 0) s += 0.1; // capitulation bounce
  return s;
}

function computeDesired(state: BarsState, t: number, equityUsd: number): void {
  const symbols = [...state.symbols.keys()].sort();
  const capWeight = Math.min(0.245, state.hello.caps.max_weight_bps / 10000 - 0.005);
  const scores = new Map<string, number>();
  for (const s of symbols) {
    const v = score(s);
    if (v !== null) scores.set(s, v);
  }
  if (scores.size === 0) {
    desired = new Map(symbols.map((s) => [s, P.startExposure / symbols.length]));
    return;
  }
  const vals = [...scores.values()].sort((a, b) => a - b);
  const median = vals[Math.floor(vals.length / 2)]!;
  const breadth = vals.filter((v) => v > 0).length / vals.length;
  let exposure = P.baseExposure + P.medianGain * median + P.breadthGain * (breadth - 0.5);
  exposure = Math.max(P.minExposure, Math.min(P.maxExposure, exposure));
  if (peakEquity > 0 && equityUsd < peakEquity * (1 - P.drawdownBrake) && median < 0) {
    exposure *= 0.45;
  }
  // Softmax composition, capped, overflow redistributed to uncapped names.
  const weights = new Map<string, number>();
  let denom = 0;
  for (const s of symbols) denom += Math.exp(P.tilt * (scores.get(s) ?? 0));
  for (const s of symbols) weights.set(s, (Math.exp(P.tilt * (scores.get(s) ?? 0)) / denom) * exposure);
  for (let pass = 0; pass < 3; pass++) {
    let over = 0;
    for (const s of symbols) {
      const w = weights.get(s)!;
      if (w > capWeight) { over += w - capWeight; weights.set(s, capWeight); }
    }
    const room = symbols.filter((s) => weights.get(s)! < capWeight);
    if (over <= 0 || room.length === 0) break;
    for (const s of room) weights.set(s, weights.get(s)! + over / room.length);
  }
  // Step from current weights toward the target (full step if decisive).
  const step = Math.abs(median) > P.decisive ? 1 : P.neutralStep;
  const next = new Map<string, number>();
  for (const s of symbols) {
    const pos = state.positions.get(s);
    const cur = pos && equityUsd > 0
      ? Number(state.value(s, pos.qty)) / 10 ** state.hello.capital.quote_scale / equityUsd
      : 0;
    let w = cur + step * ((weights.get(s) ?? 0) - cur);
    if (t >= P.lastBuyBar) w = Math.min(w, cur); // no new exposure late
    next.set(s, Math.max(0, Math.min(capWeight, w)));
  }
  desired = next;
}

await runBars({
  onBatch(state, batch) {
    record(state, batch);
    if (state.warmingUp) return [];
    const t = state.seq - state.warmupBars;
    const quoteScale = 10 ** state.hello.capital.quote_scale;
    const equityUsd = Number(state.equity) / quoteScale;
    if (equityUsd > peakEquity) peakEquity = equityUsd;

    if (desired.size === 0) computeDesired(state, t, equityUsd);
    else if (t >= P.firstSignalBar && (t - P.firstSignalBar) % P.rebalanceEvery === 0) {
      computeDesired(state, t, equityUsd);
    }

    const minNotional = BigInt(state.hello.fees.min_notional_quote_units);
    const maxOrders = state.hello.caps.max_orders_per_bar;
    const orders: OrderInput[] = [];
    const symbols = [...state.symbols.keys()].sort();

    // Sells first (their proceeds cannot fund same-reply buys, so buys use
    // only cash already on hand and any remainder queues to the next bar
    // because `desired` persists).
    for (const s of symbols) {
      if (orders.length >= maxOrders) break;
      const pos = state.positions.get(s);
      if (!pos || pos.qty === 0n) continue;
      const curUsd = Number(state.value(s, pos.qty)) / quoteScale;
      const targetUsd = (desired.get(s) ?? 0) * equityUsd;
      const excess = curUsd - targetUsd;
      if (excess > P.deadband * equityUsd && curUsd > 0) {
        const frac = Math.min(1, excess / curUsd);
        const qty = (pos.qty * BigInt(Math.floor(frac * 1_000_000))) / 1_000_000n;
        if (qty > 0n && state.value(s, qty) >= minNotional) {
          orders.push({ side: 'sell', symbol: s, qty, max_slippage_bps: P.slippageBps });
        }
      }
    }
    let cashLeft = state.cash;
    for (const s of symbols) {
      if (orders.length >= maxOrders) break;
      if (t >= P.lastBuyBar) break;
      const pos = state.positions.get(s);
      const curUsd = pos ? Number(state.value(s, pos.qty)) / quoteScale : 0;
      const targetUsd = (desired.get(s) ?? 0) * equityUsd;
      const gap = targetUsd - curUsd;
      if (gap <= P.deadband * equityUsd) continue;
      let spend = BigInt(Math.floor(gap * quoteScale));
      const room = state.weightRoom(s);
      if (spend > room) spend = room;
      const cashCap = (cashLeft * 999n) / 1000n;
      if (spend > cashCap) spend = cashCap;
      if (spend >= minNotional && spend > 0n) {
        orders.push({ side: 'buy', symbol: s, notional_quote_units: spend, max_slippage_bps: P.slippageBps });
        cashLeft -= spend;
      }
    }
    return orders;
  },
});
