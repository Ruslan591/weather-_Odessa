# -*- coding: utf-8 -*-
"""fx_study.py -- channel-regression bounce (same code as chan_htf_study: gen_bounce 'opp') on FX hourly BID data, spread instead of crypto fees.
Cost per trade = full spread (all-in, typical retail ECN incl. commission) in %% of price: FEE_M = FEE_T = spread/2 so every trade pays exactly one spread. Sensitivity x1 / x2.
Reported: net, control (same geometry at random bars), sum R by half-year (stability criterion: positive in >= 4 of 6 half-years), max drawdown in R, balance needed for 2%% risk."""
import sys, os, json, time, urllib.request
import numpy as np
RAW = "https://raw.githubusercontent.com/ruslan591/weather-_Odessa/main/scripts/chan_htf_study.py"
SRC = urllib.request.urlopen(RAW, timeout=30).read().decode().rstrip()
assert SRC.endswith("main()"); SRC = SRC[:-6].replace("0.005 * lv", "FLOOR * lv")
sys.argv = ["x", "4h", "1000"]; ns = {"__name__": "fxs"}; exec(compile(SRC, "chan_htf_study", "exec"), ns); ns["FLOOR"] = 0.0
ch_regression, atr14, gen_bounce, real_trades, control_trades, fmt = (ns[k] for k in ("ch_regression", "atr14", "gen_bounce", "real_trades", "control_trades", "fmt"))
SPR = {"EURUSD": 0.6, "GBPUSD": 0.9, "USDJPY": 0.7, "AUDUSD": 0.8, "USDCAD": 1.1, "USDCHF": 1.1, "NZDUSD": 1.2, "EURJPY": 1.2, "GBPJPY": 1.8, "EURGBP": 1.0}   # pips
def pipsize(p): return 0.01 if p.endswith("JPY") else 0.0001
def bars(pair, tf):
    a = np.load("/tmp/fx/%s.npy" % pair).copy()
    if a[:, 0].max() < 1e11: a[:, 0] *= 1000
    elif a[:, 0].max() > 1e14: a[:, 0] //= 1000
    if tf == "1h": return a
    step = {"4h": 4 * 3600000, "1d": 86400000}[tf]
    k = (a[:, 0] // step).astype(np.int64); idx = np.flatnonzero(np.diff(k)) + 1; st = np.r_[0, idx]; en = np.r_[idx, len(a)]
    return np.array([[k[s] * step, a[s, 1], a[s:e, 2].max(), a[s:e, 3].min(), a[e - 1, 4], a[s:e, 5].sum()] for s, e in zip(st, en)])
def half(t):
    g = time.gmtime(t / 1000); return "%dH%d" % (g.tm_year, 1 if g.tm_mon <= 6 else 2)
pairs = [p for p in SPR if os.path.exists("/tmp/fx/%s.npy" % p)]
if "XAUUSD" in sys.argv[1:] or os.path.exists("/tmp/fx/XAUUSD.npy"):
    pass
print("pairs:", pairs, flush=True)
for TF, FLR in (("1h", 0.0), ("1h", 0.001), ("4h", 0.0), ("4h", 0.001)):
    ns["FLOOR"] = FLR
    rng = np.random.default_rng(7); real, ctl, rec = [], [], []; att_all = 0; per = {}
    for p in pairs:
        a = bars(p, TF)
        if len(a) < 1500: continue
        ts, o, h, l, c = a[:, 0].astype(np.int64), a[:, 1], a[:, 2], a[:, 3], a[:, 4]
        spr = SPR[p] * pipsize(p) / float(np.median(c)) * 100
        ns["FEE_M"] = ns["FEE_T"] = spr / 2
        atr = atr14(h, l, c); up, lw, dr = ch_regression(h, l, c, atr)
        orders = gen_bounce(c, atr, up, lw, dr, "opp")
        rt, att = real_trades(o, h, l, c, orders); att_all += att
        real += rt; ctl += control_trades(o, h, l, c, atr, orders, rng)
        for x in rt: rec.append((int(ts[x["fill"]]), x["gross"], x["fee"], x["rp"], p))
        n = np.array([x["gross"] - x["fee"] for x in rt]) if rt else np.array([0.0])
        per[p] = (len(rt), n.mean(), spr, float(np.median([x["rp"] for x in rt])) if rt else 0)
    print("\n==== FX %s, bounce/opp, min stop floor %.2f%% of price, %d pairs, %d trades ====" % (TF, FLR * 100, len(pairs), len(real)), flush=True)
    for mult in (1, 2):
        sc = lambda L: [dict(x, fee=x["fee"] * mult) for x in L]
        print("spread x%d  REAL   %s" % (mult, fmt(sc(real), max(att_all, 1))))
        print("spread x%d  CONTROL %s" % (mult, fmt(sc(ctl), max(att_all, 1), ns["DRAWS"])))
        R = sorted((t, (g - f * mult) / rp) for t, g, f, rp, _ in rec)
        hv = {}
        for t, r in R: hv.setdefault(half(t), []).append(r)
        cum = np.cumsum([r for _, r in R]); dd = (np.maximum.accumulate(cum) - cum).max() if len(cum) else 0
        pos = sum(1 for v in hv.values() if sum(v) > 0)
        print("   sumR by half-year: " + " ".join("%s %+.0f(%d)" % (k, sum(v), len(v)) for k, v in sorted(hv.items())))
        print("   positive halves %d/%d | total R %+.0f | max drawdown %.0f R | avg R %+.3f" % (pos, len(hv), cum[-1] if len(cum) else 0, dd, np.mean([r for _, r in R]) if R else 0))
    print("   per pair (n, mean net %% at x1, spread %%, median stop %%): " + "; ".join("%s %d %+.3f %.4f %.2f" % (k, *v) for k, v in per.items()))
    rp = np.array([x[3] for x in rec])
    if len(rp):
        print("   stop median %.2f%% p90 %.2f%%. Balance for 2%% risk on one min trade, notional by lot: micro 1000 units (~$1100): %.0f $ (median stop) / %.0f $ (p90); nano 100 units: %.0f / %.0f $" % (np.median(rp), np.percentile(rp, 90), 1100 * np.median(rp) / 100 / 0.02, 1100 * np.percentile(rp, 90) / 100 / 0.02, 110 * np.median(rp) / 100 / 0.02, 110 * np.percentile(rp, 90) / 100 / 0.02))
print("DONE")
