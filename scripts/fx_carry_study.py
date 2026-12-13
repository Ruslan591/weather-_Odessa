# -*- coding: utf-8 -*-
"""fx_carry_study.py -- currency carry (+momentum filter), parameters fixed BEFORE running (docs/topics/edge_search.md).
 Universe: 7 currencies vs USD (EUR GBP AUD NZD JPY CAD CHF), spot from HistData daily 2003-2026, policy rates from BIS (monthly, previous month's value used).
 A: monthly rebalance, long the 3 highest-rate currencies, short the 3 lowest (each 1/3), vs USD.  B: A but a position is kept only if the 12m spot momentum of that currency has the same sign.
 C: every currency long if its rate > USD rate else short, equal weights, gross 1.
 P&L = spot return + interest accrual (rate_c - rate_USD)/365 per calendar day, signed by position. Costs: half-spread x |change in position| (x1/x2/x3) and a broker swap markup haircut on gross notional (0 / 1 / 2 % per year).
 Criteria: Sharpe net > 0.3, positive in >= 60% of years, last 10 years separately, carry crash (worst year) reported."""
import os, json, numpy as np, pandas as pd, warnings
warnings.filterwarnings("ignore")
def day_series(p):
    parts = []
    if os.path.exists("/tmp/fxd/%s.npy" % p):
        a = np.load("/tmp/fxd/%s.npy" % p); parts.append(pd.Series(a[:, 4], index=pd.to_datetime(a[:, 0] // 1000, unit="s").normalize()))
    if os.path.exists("/tmp/fx/%s.npy" % p):
        a = np.load("/tmp/fx/%s.npy" % p).copy()
        if a[:, 0].max() < 1e11: a[:, 0] *= 1000
        elif a[:, 0].max() > 1e14: a[:, 0] //= 1000
        h = pd.DataFrame({"c": a[:, 4], "n": 1}, index=pd.to_datetime(a[:, 0] // 1000, unit="s")).resample("1D").agg({"c": "last", "n": "sum"})
        parts.append(h[h["n"] >= 6]["c"][lambda s: s.index >= "2021-01-01"])
    s = pd.concat(parts); s = s[~s.index.duplicated(keep="last")].sort_index(); return s[s.index.dayofweek < 5]
MAP = {"EUR": ("EURUSD", 0, 0.6), "GBP": ("GBPUSD", 0, 0.9), "AUD": ("AUDUSD", 0, 0.8), "NZD": ("NZDUSD", 0, 1.2), "JPY": ("USDJPY", 1, 0.7), "CAD": ("USDCAD", 1, 1.1), "CHF": ("USDCHF", 1, 1.1)}
px, sprf = {}, {}
for c, (p, inv, pips) in MAP.items():
    s = day_series(p); v = 1.0 / s if inv else s; px[c] = v
    sprf[c] = pips * (0.01 if "JPY" in p else 0.0001) / s
P = pd.DataFrame(px).sort_index(); P = P[P.notna().sum(axis=1) >= 5]; SP = pd.DataFrame(sprf).reindex(P.index)
R = P.pct_change(); MOM = P / P.shift(252) - 1
rates = json.load(open("/tmp/rates_bis.json"))
def rate(c, d):
    k = (d.to_period("M") - 1).strftime("%Y-%m"); return rates[c].get(k, np.nan)
months = P.index.to_period("M"); first = pd.Series(P.index, index=P.index).groupby(months).first().values
diff = pd.DataFrame(index=P.index, columns=P.columns, dtype=float)
for c in P.columns:
    diff[c] = [rate(c, d) - rate("USD", d) for d in P.index]
def weights(kind):
    W = pd.DataFrame(np.nan, index=P.index, columns=P.columns)
    for d in first:
        cur = diff.loc[d].dropna(); cur = cur[P.loc[d].notna()]
        if len(cur) < 5: continue
        w = pd.Series(0.0, index=P.columns)
        if kind in ("A", "B"):
            o = cur.sort_values(); k = 3
            for c in o.index[-k:]: w[c] = 1.0 / k
            for c in o.index[:k]: w[c] = -1.0 / k
            if kind == "B":
                m = MOM.loc[d]
                for c in P.columns:
                    if w[c] != 0 and (np.isnan(m[c]) or np.sign(m[c]) != np.sign(w[c])): w[c] = 0.0
        else:
            for c in cur.index: w[c] = np.sign(cur[c]) / len(cur)
        W.loc[d] = w
    return W.ffill()
gap = pd.Series(P.index, index=P.index).diff().dt.days.fillna(1)
def run(kind, smult, haircut):
    W = weights(kind).fillna(0); Wp = W.shift(1).fillna(0)
    spot = (Wp * R).sum(axis=1); carry = (Wp * (diff / 100.0).fillna(0)).sum(axis=1) * gap / 365.0
    cost = (W.diff().abs().fillna(0) * SP.fillna(0) / 2 * smult).sum(axis=1) + Wp.abs().sum(axis=1) * haircut / 100.0 / 365.0 * gap
    ok = W.abs().sum(axis=1).shift(1) > 0
    return (spot + carry - cost)[ok], spot[ok], carry[ok], W
def stats(net, label):
    ann = net.mean() * 252; v = net.std() * np.sqrt(252); sh = ann / v; yrs = len(net) / 252
    eq = (1 + net).cumprod(); dd = (1 - eq / eq.cummax()).max(); y = net.groupby(net.index.year).apply(lambda x: (1 + x).prod() - 1)
    def shp(a, b):
        x = net[(net.index.year >= a) & (net.index.year <= b)]; return x.mean() * 252 / (x.std() * np.sqrt(252)) if len(x) > 100 else float("nan")
    print("%-26s ann %+5.1f%% vol %4.1f%% Sharpe %+5.2f (t %+4.1f) maxDD %3.0f%% | positive years %d/%d (worst %+.0f%%) | Sharpe 2003-12 %+5.2f, 2013-26 %+5.2f, last 10y %+5.2f" % (label, 100 * ann, 100 * v, sh, sh * np.sqrt(yrs), 100 * dd, (y > 0).sum(), len(y), 100 * y.min(), shp(2003, 2012), shp(2013, 2026), shp(2017, 2026)))
    return y
print("period %s .. %s, %d currencies" % (P.index[0].date(), P.index[-1].date(), P.shape[1]), flush=True)
for kind in ("A", "B", "C"):
    for smult, hc in ((1, 0), (2, 1), (3, 2)):
        net, spot, carry, W = run(kind, smult, hc)
        y = stats(net, "%s spread x%d swap markup %d%%" % (kind, smult, hc))
        if (smult, hc) == (1, 0):
            print("      spot-only Sharpe %+.2f (ann %+.1f%%) | carry accrual only ann %+.1f%% | avg gross %.2f | yearly: %s" % (spot.mean() * 252 / (spot.std() * np.sqrt(252)), 100 * spot.mean() * 252, 100 * carry.mean() * 252, W.abs().sum(axis=1).mean(), " ".join("%d:%+.0f" % (k, 100 * v) for k, v in y.items())))
        if (smult, hc) == (2, 1):
            v = net.std() * np.sqrt(252); lev = 0.10 / v; g = W.abs().sum(axis=1).mean() * lev
            npos = int((W.iloc[-1] != 0).sum()) or 6
            print("      to run at 10%% vol: leverage %.1fx on this weighting (gross %.2f x equity); %d positions -> balance micro(1000u~$1100) ~$%.0f, nano(100u~$110) ~$%.0f; ann return at 10%% vol ~ %+.1f%%" % (lev, g, npos, npos * 1100 / g, npos * 110 / g, 100 * net.mean() * 252 * lev))
print("DONE")
