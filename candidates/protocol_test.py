#!/usr/bin/env python3
"""Feed synthetic bars-replay/v1 lines to main.ts twice; replies must match."""
import json, math, random, subprocess, sys

SYMS = ["FARTCOIN","JITOSOL","POPCAT","RAY","SOL","WETH","WIF"]
rng = random.Random(7)
prices = {s: 100.0 for s in SYMS}
cash = 10_000_000_000  # quote units, scale 6 -> $10,000
pos = {}  # sym -> qty units (qty_scale 6)
lines = []
hello = {"type":"hello","protocol":"agent-fun/bars-replay/v1","seed":"42",
 "symbols":[{"symbol":s,"mint":"x","price_scale":6,"qty_scale":6} for s in SYMS],
 "capital":{"quote":"USDC","quote_scale":6,"quote_units":str(cash)},
 "bar_interval":"1h","first_close_ms":0,
 "caps":{"max_open_positions":7,"max_orders_per_bar":10,"max_weight_bps":2500,"shorts":False,"leverage":False},
 "fees":{"fee_bps":10,"slippage_bps":5,"min_notional_quote_units":"1000000"},
 "latency_bars":1,"warmup_bars":10}
lines.append(json.dumps(hello))
# We cannot know orders before running; use a static account (all cash) --
# enough to exercise signal/order code paths and determinism.
for seq in range(82):
    bars = []
    drift = -0.004 if 30 <= seq < 50 else 0.003
    for s in SYMS:
        o = prices[s]; prices[s] *= math.exp(drift + rng.gauss(0, 0.01))
        c = prices[s]
        bars.append({"symbol":s,"t":seq*3600000,"o":str(int(o*1e6)),"h":str(int(max(o,c)*1e6)),
                     "l":str(int(min(o,c)*1e6)),"c":str(int(c*1e6)),"v":None,
                     "o_depth":["500000000000"],"c_depth":["500000000000"]})
    acct = {"cash_quote_units":str(cash),"positions":[],"equity_quote_units":str(cash)}
    lines.append(json.dumps({"type":"batch","seq":seq,"t":seq*3600000,"bars":bars,"fills":[],"account":acct}))
lines.append(json.dumps({"type":"done","seq":82,"reason":"end_of_data",
    "account":{"cash_quote_units":str(cash),"positions":[],"equity_quote_units":str(cash)}}))
inp = "\n".join(lines) + "\n"
outs = []
for _ in range(2):
    r = subprocess.run(["node","main.ts"], input=inp, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    outs.append(r.stdout)
assert outs[0] == outs[1], "non-deterministic"
replies = [json.loads(l) for l in outs[0].strip().split("\n")]
orders = sum(len(r["orders"]) for r in replies)
print(f"replies={len(replies)} orders={orders} deterministic=YES bytes={len(outs[0])}")
print("first non-empty:", next(r for r in replies if r["orders"]))
