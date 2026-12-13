# -*- coding: utf-8 -*-
"""Сезонник: ротация по моментуму против случайного выбора монеты (те же недели, тот же фильтр BTC>SMA200, те же комиссии).
Запуск на VPS: cd /opt/trading-bot && venv/bin/python /tmp/sez_random.py   (данные data/*_USDT_1d.csv, логика из rotation.py)"""
import glob, os, sys
import numpy as np
import pandas as pd

C, START, TOPN = 0.0015, 210, 15
NSEED = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
O, CL, V = {}, {}, {}
EXTRA = os.environ.get("EXTRA_DIR")
FILES = sorted(glob.glob("data/*_USDT_1d.csv")) + (sorted(glob.glob(EXTRA + "/*_USDT_1d.csv")) if EXTRA else [])
for f in FILES:
    s = os.path.basename(f).split("_")[0]
    d = pd.read_csv(f, parse_dates=["time"]).set_index("time")
    d = d[~d.index.duplicated()].sort_index()
    O[s], CL[s], V[s] = d.open, d.close, d.volume
O, CL, V = pd.DataFrame(O), pd.DataFrame(CL), pd.DataFrame(V)
cols = list(CL.columns)
dates = CL.index
dv = (CL * V).rolling(30).mean()
elig = (CL.notna() & (dv.rank(axis=1, ascending=False) <= TOPN)).to_numpy()
btc = CL["BTC"]
ok = (btc > btc.rolling(200).mean()).to_numpy()
mom = {L: (CL / CL.shift(L) - 1).to_numpy() for L in (14, 30, 60)}
O_, CL_ = O.to_numpy(), CL.to_numpy()
T, M = O_.shape
asset_ret = np.nan_to_num(O_[2:] / O_[1:-1] - 1)
idx = dates[START:T - 2]
yrs = idx.year


def run(N, L, R, mode="mom", rng=None, need_pos=True):
    w = np.zeros(M)
    rets = np.zeros(T)
    for t in range(START, T - 2):
        if not ok[t]:
            nw = np.zeros(M)
        elif (t - START) % R == 0:
            if mode == "mom":
                sc = np.where(elig[t] & (mom[L][t] > 0), mom[L][t], -np.inf)
                sel = [i for i in np.argsort(-sc)[:N] if np.isfinite(sc[i])]
            else:
                pool = np.where(elig[t] & ((mom[L][t] > 0) if need_pos else True))[0]
                sel = list(rng.choice(pool, size=min(N, len(pool)), replace=False)) if len(pool) else []
            nw = np.zeros(M)
            if sel:
                nw[sel] = 1.0 / len(sel)
        else:
            nw = w * (~np.isnan(CL_[t]))
        rets[t] = (nw * asset_ret[t]).sum() - C * np.abs(nw - w).sum()
        w = nw
    return rets[START:T - 2]


def met(r):
    eq = np.cumprod(1 + r)
    pk = np.maximum.accumulate(eq)
    n = len(r)
    return dict(x=eq[-1], cagr=(eq[-1] ** (365 / n) - 1) * 100, dd=((pk - eq) / pk).max() * 100,
                is_x=np.prod(1 + r[yrs <= 2022]), oos_x=np.prod(1 + r[yrs >= 2023]))



btc_r = asset_ret[START:T - 2, cols.index("BTC")].copy()
h = btc_r.copy(); h[0] -= C
f = np.where(ok[START:T - 2], btc_r, 0.0) - C * np.abs(np.diff(ok[START:T - 2].astype(float), prepend=0))
R_ = {"holdBTC": h, "BTC>SMA200": f, "N1L14R7": run(1, 14, 7, "mom"), "N2L30R7": run(2, 30, 7, "mom"), "N3L30R7": run(3, 30, 7, "mom")}
hy = np.array(["%dH%d" % (d.year, 1 if d.month <= 6 else 2) for d in idx])
halves = sorted(set(hy))
print("universe", len(cols), "coins; period", idx[0].date(), "..", idx[-1].date())
print("half-year returns %: " + " ".join("%7s" % x for x in halves))
H = {}
for k, r in R_.items():
    H[k] = [100 * (np.prod(1 + r[hy == x]) - 1) for x in halves]
    print("%-11s " % k + " ".join("%7.0f" % v for v in H[k]))
for k in ("N1L14R7", "N2L30R7", "N3L30R7"):
    ex = [a - b for a, b in zip(H[k], H["BTC>SMA200"])]
    pos = sum(1 for v in H[k] if v > 0); beat = sum(1 for v in ex if v > 0)
    last6 = ex[-6:]
    print("%s: positive halves %d/%d, beats the plain BTC>SMA200 filter in %d/%d halves; last 6 halves: %d/6 beat, sum excess %+.0f pp; vs holdBTC last 6: %d/6" % (k, pos, len(halves), beat, len(halves), sum(1 for v in last6 if v > 0), sum(last6), sum(1 for a, b in zip(H[k][-6:], H["holdBTC"][-6:]) if a > b)))
print("trades per year (rebalances with a pick): N1L14R7 ~", int(((np.arange(len(idx)) % 7) == 0).sum() / (len(idx) / 365)), "max")
print("DONE")
