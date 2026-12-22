# -*- coding: utf-8 -*-
"""Кросс-секционный моментум, USDT-M фьючерсы, дневки (архив data.binance.vision, включая снятые с торгов). Правила зафиксированы до прогона.
Понедельник 00:00 UTC: вселенная = 30 монет с наибольшим медианным оборотом за 30 дней; доходность за 14 дней по закрытиям до воскресенья;
лонг 5 лучших, шорт 5 худших, по 10% капитала (суммарно 1x); вход по open понедельника, держим 7 дней.
Издержки 0.07% на сторону от изменения позиции, фандинг фактический. Период 2020-2024; 2025+ не скачивается (holdout).
Критерий: плюс после всех издержек и просадка <= 35%. Дни ребаланса кроме понедельника - только проверка устойчивости."""
import sys, os, io, re, json, time, math, zipfile, random, pickle, urllib.request, urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import numpy as np
Y0, Y1 = (int(sys.argv[1]), int(sys.argv[2])) if len(sys.argv) > 2 else (2020, 2024)
S3 = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision?delimiter=/&prefix="
DL = "https://data.binance.vision/"; DAY = 86400000; COST = 0.0007; CACHE = "/tmp/xs"
os.makedirs(CACHE, exist_ok=True)
STABLE = {"USDCUSDT", "BUSDUSDT", "TUSDUSDT", "FDUSDUSDT", "USDPUSDT", "DAIUSDT", "BTCDOMUSDT", "DEFIUSDT", "FOOTBALLUSDT", "BLUEBIRDUSDT", "EURUSDT"}


def get(u):
    for n in range(4):
        try: return urllib.request.urlopen(urllib.parse.quote(u, safe=":/?&=%-_."), timeout=40).read()
        except Exception:
            if n == 3: raise
            time.sleep(2 * (n + 1))


def ls(prefix):
    out = []; mark = ""
    while True:
        x = get(S3 + prefix + ("&marker=" + mark if mark else "")).decode()
        out += re.findall(r"<Prefix>([^<]+/)</Prefix>", x)[1:] if "<CommonPrefixes>" in x else []
        keys = re.findall(r"<Key>([^<]+\.zip)</Key>", x); out += keys
        m = re.search(r"<NextMarker>([^<]+)</NextMarker>", x)
        if "<IsTruncated>true" not in x: return out
        mark = m.group(1) if m else keys[-1]


def rows(key):
    z = zipfile.ZipFile(io.BytesIO(get(DL + key)))
    return [l.split(",") for l in z.read(z.namelist()[0]).decode().splitlines() if l[:1].isdigit()]


def inrange(key):
    m = re.search(r"-(\d{4})-(\d\d)\.zip$", key); return bool(m) and Y0 - 1 <= int(m.group(1)) <= Y1


def klines(sym):
    out = []
    for k in ls("data/futures/um/monthly/klines/%s/1d/" % sym):
        if inrange(k): out += [(int(r[0]) // DAY, float(r[1]), float(r[4]), float(r[7])) for r in rows(k)]
    return sym, out


def funding(sym):
    out = {}
    for k in ls("data/futures/um/monthly/fundingRate/%s/" % sym):
        if inrange(k):
            for r in rows(k):
                d = (int(r[0]) - 3600000) // DAY       # выплата 00:00 относится к позиции прошедшего дня
                out[d] = out.get(d, 0.0) + float(r[2])
    return sym, out


def main():
    t0 = time.time()
    f = "%s/k_%d_%d.pkl" % (CACHE, Y0, Y1)
    if os.path.exists(f): K = pickle.load(open(f, "rb"))
    else:
        syms = [p.rstrip("/").split("/")[-1] for p in ls("data/futures/um/monthly/klines/")]
        syms = [s for s in syms if s.endswith("USDT") and "_" not in s and s not in STABLE]
        print("symbols", len(syms), flush=True)
        with ThreadPoolExecutor(16) as P: K = dict(P.map(klines, syms))
        K = {s: v for s, v in K.items() if v}; pickle.dump(K, open(f, "wb"))
    print("with data", len(K), "%.0fs" % (time.time() - t0), flush=True)
    d0 = int(datetime(Y0 - 1, 1, 1, tzinfo=timezone.utc).timestamp()) // 86400; d1 = int(datetime(Y1 + 1, 1, 1, tzinfo=timezone.utc).timestamp()) // 86400
    start = int(datetime(Y0, 1, 1, tzinfo=timezone.utc).timestamp()) // 86400
    names = sorted(K); N = d1 - d0; M = len(names)
    O = np.full((M, N), np.nan); C = O.copy(); V = O.copy()
    for j, s in enumerate(names):
        for d, o, c, q in K[s]:
            if d0 <= d < d1 and q > 0: O[j, d - d0] = o; C[j, d - d0] = c; V[j, d - d0] = q

    def universe(i):
        w = V[:, i - 30:i]; ok = (~np.isnan(w)).all(axis=1) & ~np.isnan(C[:, i - 15]) & ~np.isnan(O[:, i])
        idx = np.where(ok)[0]
        return idx[np.argsort(-np.median(w[idx], axis=1))][:30] if len(idx) else idx

    first = {wd: [i for i in range(start - d0, N - 6) if (i + d0 + 3) % 7 == wd] for wd in range(7)}
    U = {}
    for wd in range(7):
        for i in first[wd]: U[i] = universe(i)
    need = sorted({names[j] for u in U.values() for j in u})
    g = "%s/f_%d_%d.pkl" % (CACHE, Y0, Y1)
    if os.path.exists(g): F = pickle.load(open(g, "rb"))
    else:
        with ThreadPoolExecutor(16) as P: F = dict(P.map(funding, need))
        pickle.dump(F, open(g, "wb"))
    FM = np.zeros((M, N)); miss = 0
    for j, s in enumerate(names):
        if s in F and not F[s]: miss += 1
        for d, v in F.get(s, {}).items():
            if d0 <= d < d1: FM[j, d - d0] = v
    print("universe coins ever", len(need), "without funding files", miss, "%.0fs" % (time.time() - t0), flush=True)

    def run(wd, pick=None, parts=False):
        eq = 1.0; prev = {}; curve = [1.0]; weeks = []; acc = {"long": 0.0, "short": 0.0, "fund": 0.0, "cost": 0.0}; dates = []
        for i in first[wd]:
            u = U[i]
            if len(u) < 30: continue
            if pick: lg, sh = pick(u)
            else:
                m = C[u, i - 1] / C[u, i - 15] - 1; o = u[np.argsort(m)]; sh, lg = o[:5], o[-5:]
            w = {int(j): 0.1 for j in lg}; w.update({int(j): -0.1 for j in sh})
            cost = COST * sum(abs(w.get(j, 0) - prev.get(j, 0)) for j in set(w) | set(prev))
            px = {}; last = {j: O[j, i] for j in w}; val = 0.0; fund = 0.0; lp = sp = 0.0
            for k in range(7):
                for j in w:
                    if not np.isnan(C[j, i + k]): last[j] = C[j, i + k]; fund += w[j] * FM[j, i + k] * last[j] / O[j, i]
                lp = sum(w[j] * (last[j] / O[j, i] - 1) for j in w if w[j] > 0); sp = sum(w[j] * (last[j] / O[j, i] - 1) for j in w if w[j] < 0)
                curve.append(eq * (1 + lp + sp - fund - cost)); dates.append(i + k)
            r = lp + sp - fund - cost
            prev = {j: w[j] * (last[j] / O[j, i]) / (1 + r) for j in w if not np.isnan(C[j, i + 6])}   # веса после дрейфа
            eq *= max(1 + r, 0.0); weeks.append((i + d0, r))
            acc["long"] += lp; acc["short"] += sp; acc["fund"] -= fund; acc["cost"] -= cost
        c = np.array(curve); dd = float((1 - c / np.maximum.accumulate(c)).max())
        return eq, dd, weeks, acc

    def show(name, res):
        eq, dd, weeks, acc = res; r = np.array([x[1] for x in weeks]); n = len(r)
        yrs = {}
        for d, v in weeks: y = datetime.fromtimestamp(d * 86400, timezone.utc).year; yrs[y] = yrs.get(y, 1.0) * (1 + v)
        print("%-8s weeks=%d x%.2f cagr=%+.0f%% maxDD=%.0f%% mean/wk=%+.3f%% t=%+.2f pos=%.0f%% sharpe=%.2f" % (
            name, n, eq, 100 * (eq ** (52.18 / n) - 1) if eq > 0 else -100, 100 * dd, 100 * r.mean(), r.mean() / (r.std(ddof=1) / math.sqrt(n)), 100 * (r > 0).mean(), r.mean() / r.std(ddof=1) * math.sqrt(52.18)))
        print("         sum of weekly %%: long %+.0f short %+.0f funding %+.0f costs %+.0f" % tuple(100 * acc[k] for k in ("long", "short", "fund", "cost")))
        print("         by year: " + " ".join("%d %+.0f%%" % (y, 100 * (v - 1)) for y, v in sorted(yrs.items())), flush=True)

    base = run(0); print("\n== PRIMARY (Monday)"); show("monday", base)
    print("\n== robustness: other rebalance weekdays (0=Mon)")
    for wd in range(1, 7): show("wd%d" % wd, run(wd))
    random.seed(1); res = []
    def pk(u):
        s = random.sample(list(u), 10); return np.array(s[:5]), np.array(s[5:])
    for _ in range(300): res.append(run(0, pk))
    m = np.array([np.mean([x[1] for x in r[2]]) for r in res]); bm = np.mean([x[1] for x in base[2]])
    x = np.array([r[0] for r in res])
    print("\n== random 5/5 from same top30, 300 runs: final x median %.2f p95 %.2f | runs with mean/week >= strategy: %.1f%%" % (np.median(x), np.percentile(x, 95), 100 * (m >= bm).mean()))
    b = names.index("BTCUSDT"); a = first[0][0]; z = first[0][-1] + 6
    c = C[b, a:z + 1]; print("hold BTC x%.2f maxDD %.0f%%" % (c[-1] / O[b, a], 100 * np.nanmax(1 - c / np.fmax.accumulate(c))))
    print("DONE %.0fs" % (time.time() - t0))


main()
