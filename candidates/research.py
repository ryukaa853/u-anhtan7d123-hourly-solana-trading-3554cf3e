#!/usr/bin/env python3
"""Synthetic multi-regime evaluation for the Dec 23 hourly Solana bot.

No dev/final bars are available to this build (kit CLI not run), so variants
are scored on generated 72-bar paths that mix: a common crypto factor with
regime-switching drift, idiosyncratic momentum (AR(1) in returns), volatility
clustering, jumps, and a mean-reverting component. Costs: 15 bps/side
(fee+slippage) plus impact growing with notional. Baseline: equal-weight
buy-and-hold of all 7 symbols, same costs. This measures robustness across
regimes, not a forecast; parameters are chosen mid-grid, not at the optimum.
"""
import math, random, statistics as st

N = 7
BARS = 72
CAP = 10000.0

def gen_path(rng, drift, persist=0.25, revert=0.0):
    # returns[t][i], t=0..BARS (extra for next-open fills approximated by close)
    vols = [rng.uniform(0.006, 0.016) for _ in range(N)]  # hourly idio vol
    beta = [rng.uniform(0.7, 1.4) for _ in range(N)]
    regime = drift
    prev = [0.0]*N
    level = [0.0]*N  # log deviation for mean reversion
    out = []
    vol_mult = 1.0
    for t in range(BARS+1):
        if rng.random() < 0.03:
            regime = rng.choice([drift-0.0025, drift, drift+0.0025])
        vol_mult = max(0.5, min(2.2, vol_mult*0.92 + rng.gauss(0, 0.18) + 0.08))
        factor = regime + rng.gauss(0, 0.0075*vol_mult)
        row = []
        for i in range(N):
            r = beta[i]*factor + rng.gauss(0, vols[i]*vol_mult) + persist*prev[i] - revert*level[i]
            if rng.random() < 0.012:
                r += rng.gauss(0, 0.035)
            row.append(r); prev[i] = r; level[i] += r
        out.append(row)
    return out

def prices(rets):
    p = [[100.0]*(BARS+1) for _ in range(N)]
    for i in range(N):
        for t in range(BARS):
            p[i][t+1] = p[i][t]*math.exp(rets[t+1][i])
    return p

def cost(notional):
    return abs(notional)*(0.0015 + 0.004*abs(notional)/CAP)  # 15bps + impact

def run(p, cfg):
    cash = CAP; qty = [0.0]*N; trades = 0; fees = 0.0
    hist = [[] for _ in range(N)]
    peak = CAP; maxdd = 0.0; equity = CAP
    pending = None  # target weights decided, filled next bar
    for t in range(BARS):
        for i in range(N): hist[i].append(p[i][t])
        # fill pending at this bar's price (decided last bar)
        if pending is not None:
            equity = cash + sum(qty[i]*p[i][t] for i in range(N))
            # sells first
            for i in range(N):
                tgt = pending[i]*equity
                cur = qty[i]*p[i][t]
                if cur - tgt > cfg['dead']*equity:
                    sell = cur - tgt; c = cost(sell)
                    qty[i] -= sell/p[i][t]; cash += sell - c; fees += c; trades += 1
            for i in range(N):
                tgt = pending[i]*equity
                cur = qty[i]*p[i][t]
                if tgt - cur > cfg['dead']*equity and cash > 10:
                    buy = min(tgt-cur, cash*0.999); c = cost(buy)
                    qty[i] += (buy-c)/p[i][t]; cash -= buy; fees += c; trades += 1
            pending = None
        equity = cash + sum(qty[i]*p[i][t] for i in range(N))
        peak = max(peak, equity); maxdd = max(maxdd, 1-equity/peak)
        # decide
        if t == 0:
            pending = [cfg['e0']/N]*N
        elif t >= cfg['start'] and (t-cfg['start']) % cfg['rebal'] == 0 and t < cfg['lastbuy']+12:
            scores = []
            for i in range(N):
                h = hist[i]
                def mom(k):
                    return math.log(h[-1]/h[-1-k]) if len(h) > k else 0.0
                rets = [math.log(h[j]/h[j-1]) for j in range(max(1,len(h)-18), len(h))]
                vol = st.pstdev(rets) if len(rets) > 2 else 0.01
                vol = max(vol, 0.003)
                s = (cfg['w6']*mom(6) + cfg['w18']*mom(18)) / (vol*math.sqrt(6))
                # breakout bonus / capitulation bounce, small
                hi = max(h[-12:]); lo = min(h[-12:])
                if h[-1] >= hi*0.999: s += cfg['brk']
                if h[-1] <= lo*1.001 and mom(3) > 0: s += cfg['dip']
                scores.append(s)
            med = st.median(scores)
            breadth = sum(1 for s in scores if s > 0)/N
            expo = cfg['base'] + cfg['k']*med + cfg['kb']*(breadth-0.5)
            expo = max(cfg['emin'], min(cfg['emax'], expo))
            if equity < peak*(1-cfg['ddcut']) and med < 0:
                expo *= 0.45
            if t >= cfg['lastbuy']:
                expo = min(expo, sum(qty[i]*p[i][t] for i in range(N))/max(equity,1))
            # softmax weights capped at 25%
            ex = [math.exp(cfg['temp']*s) for s in scores]
            w = [e/sum(ex)*expo for e in ex]
            for _ in range(3):
                over = sum(max(0.0, x-0.25) for x in w)
                w = [min(x, 0.25) for x in w]
                room = [i for i in range(N) if w[i] < 0.25]
                if over <= 0 or not room: break
                for i in room: w[i] += over/len(room)
            cur_w = [qty[i]*p[i][t]/max(equity,1) for i in range(N)]
            alpha = cfg['alpha_fast'] if abs(med) > cfg['decisive'] else cfg['alpha']
            pending = [cur_w[i] + alpha*(w[i]-cur_w[i]) for i in range(N)]
    equity = cash + sum(qty[i]*p[i][BARS-1] for i in range(N))
    # flatten cost
    for i in range(N):
        if qty[i] > 0: fees += cost(qty[i]*p[i][BARS-1]); equity -= cost(qty[i]*p[i][BARS-1])
    return equity-CAP, maxdd, trades, fees

def bh(p):
    tot = 0.0
    for i in range(N):
        spend = CAP/N; c = cost(spend)
        q = (spend-c)/p[i][0]
        val = q*p[i][BARS-1]; tot += val - cost(val)
    return tot-CAP

def evaluate(cfg, seeds=range(400), drifts=(-0.0015,0.0,0.0015), persist=0.25, revert=0.0):
    rows = []
    for drift in drifts:
        pnl=[]; exc=[]; dd=[]; tr=[]
        for s in seeds:
            rng = random.Random(hash((s,drift,persist,revert)) & 0xffffffff)
            p = prices(gen_path(rng, drift, persist, revert))
            a,d,t,f = run(p,cfg); b = bh(p)
            pnl.append(a); exc.append(a-b); dd.append(d); tr.append(t)
        rows.append((drift, st.mean(pnl), st.mean(exc), sum(1 for e in exc if e>0)/len(exc),
                     st.mean(dd), st.mean(tr), sorted(pnl)[len(pnl)//10], sorted(pnl)[9*len(pnl)//10]))
    return rows

BASE = dict(e0=0.35, start=9, rebal=6, w6=0.65, w18=0.35, brk=0.15, dip=0.10,
            base=0.62, k=0.45, kb=0.25, emin=0.05, emax=0.97, ddcut=0.06,
            lastbuy=64, temp=0.55, alpha=0.35, alpha_fast=0.85, decisive=0.7, dead=0.02)

if __name__ == '__main__':
    import sys, json
    variants = {
        'base': {},
        'cash-heavy': dict(e0=0.15, base=0.45, emin=0.0),
        'aggressive': dict(e0=0.6, base=0.78, emin=0.15, alpha=0.55),
        'full-beta': dict(e0=0.95, base=0.92, emin=0.55, k=0.2),
        'concentrated': dict(temp=1.1),
        'equal-tilt': dict(temp=0.2),
        'fast': dict(rebal=3, alpha=0.5),
        'slow': dict(rebal=12, alpha=0.5),
        'mom18only': dict(w6=0.2, w18=0.8),
        'mom6only': dict(w6=1.0, w18=0.0),
        'no-decisive': dict(alpha_fast=0.35),
        'decisive-hard': dict(alpha_fast=1.0, decisive=0.45),
        'low-start': dict(e0=0.0),
        'high-start': dict(e0=0.8),
    }
    for name, over in variants.items():
        cfg = {**BASE, **over}
        rows = evaluate(cfg, seeds=range(250))
        agg_pnl = st.mean(r[1] for r in rows); agg_exc = st.mean(r[2] for r in rows)
        print(f"{name:15s} meanPnL={agg_pnl:8.1f} meanExcess={agg_exc:8.1f} " +
              " ".join(f"[d{r[0]:+.4f} pnl{r[1]:7.0f} exc{r[2]:7.0f} win{r[3]:.2f} dd{r[4]:.3f} tr{r[5]:.0f} p10{r[6]:7.0f} p90{r[7]:7.0f}]" for r in rows))
