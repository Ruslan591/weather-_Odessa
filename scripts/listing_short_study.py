# -*- coding: utf-8 -*-
"""listing_short_study.py -- SHORT after listing, only pairs whose USDT-M perp already existed at spot start. Stop above entry checked on 1m highs (gap-aware), time exit at close.
Net = gross - 2*taker 0.05% - 2*slippage (0.3% / 1.0% per side guesses). Funding and perp-vs-spot basis NOT modelled. Survivors only."""
import json, time, urllib.request
import numpy as np
from concurrent.futures import ThreadPoolExecutor
def get(u):
    for b in ("https://api.binance.com", "https://data-api.binance.vision"):
        try:
            return json.load(urllib.request.urlopen(b + u, timeout=20))
        except Exception:
            time.sleep(0.2)
ei = get("/api/v3/exchangeInfo")
syms = [s["symbol"] for s in ei["symbols"] if s["quoteAsset"] == "USDT" and s["status"] == "TRADING" and s.get("isSpotTradingAllowed")]
fe = json.load(urllib.request.urlopen("https://fapi.binance.com/fapi/v1/exchangeInfo", timeout=30))
perp = {s["symbol"]: int(s.get("onboardDate", 0)) for s in fe["symbols"] if s.get("contractType") == "PERPETUAL" and s["quoteAsset"] == "USDT"}
def one(s):
    if s not in perp:
        return None
    d = get("/api/v3/klines?symbol=%s&interval=1d&startTime=0&limit=1" % s)
    if not d:
        return None
    m = get("/api/v3/klines?symbol=%s&interval=1m&startTime=%d&limit=1000" % (s, int(d[0][0])))
    if not m or len(m) < 900:
        return None
    return s, np.array([[float(x) for x in r[:6]] for r in m])
with ThreadPoolExecutor(5) as ex:
    res = [r for r in ex.map(one, syms) if r]
rows = []
for s, a in res:
    t0 = int(a[0, 0]); o, h, l, c = a[:, 1], a[:, 2], a[:, 3], a[:, 4]
    if t0 < 1609459200000 or not (0 < perp[s] <= t0 + 60000):
        continue
    if h[5:65].max() / max(l[5:65].min(), 1e-12) < 1.03:
        continue
    rows.append((s, t0, o, h, l, c))
print("pairs with perp at start (since 2021, not stable-like):", len(rows), flush=True)
def half(t):
    g = time.gmtime(t / 1000); return "%dH%d" % (g.tm_year, 1 if g.tm_mon <= 6 else 2)
def sim(K, H, S):
    out = []
    for s, t0, o, h, l, c in rows:
        P = c[K - 1]; stop = P * (1 + S / 100.0); ex_ = None; hit = False
        for m in range(K, K + H):
            if h[m] >= stop:
                ex_ = max(stop, o[m]); hit = True; break
        if ex_ is None:
            ex_ = c[K + H - 1]
        out.append((t0, (P - ex_) / P * 100.0, hit))
    return out
for K in (5,):
    for H in (60, 240, 960):
        for S in (5, 10, 20, 1000):
            r = sim(K, H, S)
            g = np.array([x[1] for x in r]); hit = 100 * np.mean([x[2] for x in r])
            hv = {}
            for t, v, _ in r:
                hv.setdefault(half(t), []).append(v - 0.1 - 0.6)
            posh = sum(1 for v in hv.values() if np.mean(v) > 0 and len(v) >= 4); tot = sum(1 for v in hv.values() if len(v) >= 4)
            line = "K%d H%4d stop %s: gross mean %+.2f%% win %2.0f%% stophit %2.0f%% worst %+.1f%%" % (K, H, ("none" if S >= 1000 else "%d%%" % S), g.mean(), 100 * (g > 0).mean(), hit, g.min())
            for sl in (0.3, 1.0):
                n = g - 0.1 - 2 * sl
                line += " | net slip%.1f%%/side %+.2f%% (t %+.1f)" % (sl, n.mean(), n.mean() / (n.std() / len(n) ** 0.5))
            line += " | halves positive (slip .3, n>=4): %d/%d" % (posh, tot)
            print(line)
last = [x for x in sim(5, 240, 10) if x[0] >= 1735689600000]
print("since 2025: n %d net(slip .3, stop 10%%, 240m) mean %+.2f%%" % (len(last), np.mean([x[1] - 0.7 for x in last])))
print("DONE")
