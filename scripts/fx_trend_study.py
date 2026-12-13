# -*- coding: utf-8 -*-
"""fx_trend_study.py -- time-series momentum (trend following) on daily FX, parameters fixed BEFORE running (docs/topics/edge_search.md):
 signal at close of day t = mean of sign(return over 1m=21, 3m=63, 12m=252 trading days) [V1]; V2 = 12m only; V3 = 1m+3m only.
 position_i = signal_i * 10% / EWMA vol_i (lambda .94, annualised), cap 4x, equal weight across active instruments (divide by N), rebalance every 5 trading days.
 Cost = |change in position| * half-spread of the instrument (typical retail ECN pips, sensitivity x2 and x3 for older/wider spreads). Spot returns only: swap/rollover and carry NOT included.
 Data: HistData daily 2003-2020 + hourly-aggregated 2021-2026; 10 FX pairs + gold (from ~2009)."""
import os, sys, numpy as np, pandas as pd
SPR = {"EURUSD": 0.6, "GBPUSD": 0.9, "USDJPY": 0.7, "AUDUSD": 0.8, "USDCAD": 1.1, "USDCHF": 1.1, "NZDUSD": 1.2, "EURJPY": 1.2, "GBPJPY": 1.8, "EURGBP": 1.0, "XAUUSD": None}
def day_series(p):
    parts = []
    f1 = "/tmp/fxd/%s.npy" % p
    if os.path.exists(f1):
        a = np.load(f1); parts.append(pd.Series(a[:, 4], index=pd.to_datetime(a[:, 0] // 1000, unit="s").normalize()))
    f2 = "/tmp/fx/%s.npy" % p
    if os.path.exists(f2):
        a = np.load(f2).copy()
        if a[:, 0].max() < 1e11: a[:, 0] *= 1000
        elif a[:, 0].max() > 1e14: a[:, 0] //= 1000
        h = pd.DataFrame({"c": a[:, 4], "n": 1}, index=pd.to_datetime(a[:, 0] // 1000, unit="s"))
        d = h.resample("1D").agg({"c": "last", "n": "sum"}); d = d[d["n"] >= 6]["c"]
        parts.append(d[d.index >= "2021-01-01"])
    if not parts: return None
    s = pd.concat(parts); s = s[~s.index.duplicated(keep="last")].sort_index()
    return s[s.index.dayofweek < 5]
cl = {p: day_series(p) for p in SPR}; cl = {p: s for p, s in cl.items() if s is not None and len(s) > 500}
P = pd.DataFrame(cl).sort_index(); P = P[P.notna().sum(1) >= 5]
print("instruments:", {p: (s.index[0].date().isoformat(), len(s)) for p, s in cl.items()}, flush=True)
R = P.pct_change(); vol = R.ewm(alpha=0.06, min_periods=60).std() * np.sqrt(252)
pipsz = {p: (0.01 if p.endswith("JPY") else 0.0001) for p in P.columns}
sprf = pd.DataFrame({p: (SPR[p] * pipsz[p] / P[p] if SPR[p] else 0.25 / P[p]) for p in P.columns})   # full spread as fraction of price
def sign_ret(n): return np.sign(P / P.shift(n) - 1)
SIG = {"V1 1m+3m+12m": (sign_ret(21) + sign_ret(63) + sign_ret(252)) / 3, "V2 12m only": sign_ret(252), "V3 1m+3m": (sign_ret(21) + sign_ret(63)) / 2}
def run(sig, mult):
    w = (sig * 0.10 / vol).clip(-4, 4); w = w.where(vol.notna() & sig.notna())
    idx = np.arange(len(w)); reb = (idx % 5 == 0)
    W = w.copy(); W[~reb] = np.nan; W = W.ffill()
    active = W.notna().sum(1).replace(0, np.nan)
    Wn = W.div(active, axis=0).fillna(0)
    gross = (Wn.shift(1) * R).sum(1)                      # position fixed at close t-1, earns return of day t
    dW = Wn.diff().abs().fillna(0)
    cost = (dW * sprf / 2 * mult).sum(1)
    net = (gross - cost).where(active.shift(1).notna()).dropna()
    return net, gross.loc[net.index], Wn
def stats(net, label):
    ann = net.mean() * 252; v = net.std() * np.sqrt(252); sh = ann / v if v else float("nan"); yrs = len(net) / 252
    eq = (1 + net).cumprod(); dd = (1 - eq / eq.cummax()).max()
    y = net.groupby(net.index.year).apply(lambda x: (1 + x).prod() - 1)
    def shp(a, b):
        x = net[(net.index.year >= a) & (net.index.year <= b)]; return x.mean() * 252 / (x.std() * np.sqrt(252)) if len(x) > 50 else float("nan")
    print("%-34s ann %+5.1f%% vol %4.1f%% Sharpe %+5.2f (t %+4.1f) maxDD %3.0f%% | positive years %d/%d | Sharpe 2003-12 %+5.2f, 2013-26 %+5.2f, last 10y %+5.2f" % (label, 100 * ann, 100 * v, sh, sh * np.sqrt(yrs), 100 * dd, (y > 0).sum(), len(y), shp(2003, 2012), shp(2013, 2026), shp(2017, 2026)))
    return y
print("period %s .. %s" % (P.index[0].date(), P.index[-1].date()), flush=True)
for name, sig in SIG.items():
    for mult in (1, 2, 3):
        net, gross, Wn = run(sig, mult)
        y = stats(net, "%s spread x%d" % (name, mult))
        if mult == 1:
            gg = gross.mean() * 252 / (gross.std() * np.sqrt(252))
            print("      gross Sharpe %+.2f | turnover %.1f x equity/yr | avg gross leverage %.2f (max %.2f) | yearly: %s" % (gg, (Wn.diff().abs().sum(1)).mean() * 252, Wn.abs().sum(1).mean(), Wn.abs().sum(1).max(), " ".join("%d:%+.0f" % (k, 100 * v) for k, v in y.items())))
            if name.startswith("V1"):
                pc = {p: (Wn[p].shift(1) * R[p]).mean() * 252 for p in P.columns}
                print("      gross annual contribution by instrument (%%): " + " ".join("%s %+.2f" % (p, 100 * v) for p, v in pc.items()))
                lev = Wn.abs().sum(1).mean(); n_act = int(P.notna().iloc[-1].sum())
                print("      balance for the SAME vol profile: positions %d, min lot notional micro ~$1100 -> ~$%.0f; nano ~$110 -> ~$%.0f (gross leverage %.2f x equity)" % (n_act, n_act * 1100 / lev, n_act * 110 / lev, lev))
print("DONE")
