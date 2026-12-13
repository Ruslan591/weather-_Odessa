# -*- coding: utf-8 -*-
"""listing_wide_study.py -- all Binance USDT spot pairs: price path after the first trading minute (survivors only).
Entry at close of minute K (1 or 5), exit H minutes later. Also the SHORT side for pairs whose USDT-M perp already existed at spot start (onboardDate < first trade).
Costs not included in raw numbers; printed net lines use taker 0.05%/side + extra slippage 0.3%/side guess for the first minutes."""
import json, time, urllib.request, sys
import numpy as np
from concurrent.futures import ThreadPoolExecutor
B = "https://api.binance.com"
def get(u):
    for b in (B, "https://data-api.binance.vision"):
        try:
            return json.load(urllib.request.urlopen(b + u, timeout=20))
        except Exception:
            time.sleep(0.2)
    return None
ei = get("/api/v3/exchangeInfo")
syms = [s["symbol"] for s in ei["symbols"] if s["quoteAsset"] == "USDT" and s["status"] == "TRADING" and s.get("isSpotTradingAllowed")]
perp = {}
try:
    fe = json.load(urllib.request.urlopen("https://fapi.binance.com/fapi/v1/exchangeInfo", timeout=30))
    for s in fe["symbols"]:
        if s.get("contractType") == "PERPETUAL" and s["quoteAsset"] == "USDT":
            perp[s["symbol"]] = int(s.get("onboardDate", 0))
except Exception as e:
    print("no fapi", type(e).__name__)
print("spot usdt pairs", len(syms), "perps", len(perp), flush=True)
def one(s):
    d = get("/api/v3/klines?symbol=%s&interval=1d&startTime=0&limit=1" % s)
    if not d:
        return None
    t0d = int(d[0][0])
    m = get("/api/v3/klines?symbol=%s&interval=1m&startTime=%d&limit=1000" % (s, t0d))
    if not m or len(m) < 400:
        return None
    a = np.array([[float(x) for x in r[:6]] for r in m])
    return s, a
with ThreadPoolExecutor(5) as ex:
    res = [r for r in ex.map(one, syms) if r]
print("with 1m data", len(res), flush=True)
rows = []
for s, a in res:
    t0 = int(a[0, 0]); o, h, l, c = a[:, 1], a[:, 2], a[:, 3], a[:, 4]
    if t0 < 1609459200000:                # before 2021: early Binance, not comparable
        continue
    rng = h[5:65].max() / max(l[5:65].min(), 1e-12)
    if rng < 1.03:                        # stable-like / tokenized-stock listings
        continue
    has_perp = s in perp and 0 < perp[s] <= t0 + 60000
    rows.append(dict(sym=s, t0=t0, c=c, first=(c[0] / o[0] - 1) * 100, perp=has_perp))
print("listings since 2021 after filter:", len(rows), "with perp at start:", sum(r["perp"] for r in rows), flush=True)
def half(t):
    g = time.gmtime(t / 1000); return "%dH%d" % (g.tm_year, 1 if g.tm_mon <= 6 else 2)
def stats(v):
    v = np.array(v); return "n %3d mean %+6.2f%% median %+6.2f%% p10 %+6.1f%% p90 %+6.1f%% win %3.0f%%" % (len(v), v.mean(), np.median(v), np.percentile(v, 10), np.percentile(v, 90), 100 * (v > 0).mean())
print("first minute close/open: " + stats([r["first"] for r in rows]))
for K in (1, 5):
    for H in (15, 60, 240, 960):
        L = [(r["t0"], (r["c"][K - 1 + H] / r["c"][K - 1] - 1) * 100, r["perp"]) for r in rows if K - 1 + H < len(r["c"])]
        allv = [x[1] for x in L]
        print("\nentry close of minute %d, hold %d min, LONG: %s" % (K, H, stats(allv)))
        hv = {}
        for t, v, p in L:
            hv.setdefault(half(t), []).append(v)
        print("   by half-year mean (n): " + " ".join("%s %+.1f(%d)" % (k, np.mean(x), len(x)) for k, x in sorted(hv.items())))
        pv = [x[1] for x in L if x[2]]
        if len(pv) >= 5:
            print("   perp existed at start (n=%d): LONG mean %+.2f%% median %+.2f%% | SHORT mean %+.2f%% median %+.2f%% win %.0f%% p10(short) %+.1f%% | short net after 0.1%% fees + 0.6%% slippage guess %+.2f%%" % (len(pv), np.mean(pv), np.median(pv), -np.mean(pv), -np.median(pv), 100 * (np.array(pv) < 0).mean(), -np.percentile(pv, 90), -np.mean(pv) - 0.7))
        sv = [-x[1] for x in L]
        print("   SHORT all (not tradable without perp): " + stats(sv))
print("\nDONE")
