# -*- coding: utf-8 -*-
"""SKC: стоп и выход, которые строятся под каждую сделку (структура, шум монеты, импульс), и проверка самого входа против случайного.
Берёт кэш сигналов skc_gate_study.py (/tmp/skc_study_6000.pkl). Живые данные не трогает."""
import pickle, math, time, random
import numpy as np

D = [d for d in pickle.load(open("/tmp/skc_study_6000.pkl", "rb")) if d[1] is not None]
TM = 1800000; FI, FT, FS, SLIP = 0.02, 0.02, 0.05, 0.02


def fill(a, i, sg):
    t, o, h, l, c = a; d = sg["dir"]; E = sg["entry"]; at = sg["atr"]
    for k in range(i + 1, min(i + 4, len(c))):
        if k > i + 1 and d * (c[k - 1] - E) / at > 0.5: return None
        if d * (o[k] - E) <= 0: return k, float(o[k])
        if (d > 0 and l[k] <= E) or (d < 0 and h[k] >= E): return k, E
    return None


def noise(a, i, d):
    """Обычный прокол этой монеты против сделки: 75-й перцентиль хвоста свечи за 100 свечей."""
    t, o, h, l, c = a; s = slice(i - 99, i + 1)
    w = (np.minimum(o[s], c[s]) - l[s]) if d > 0 else (h[s] - np.maximum(o[s], c[s]))
    return float(np.percentile(w, 75))


def stop_of(mode, a, i, sg, fp):
    d = sg["dir"]; at = sg["atr"]
    if mode == "base": return sg["lvl"] - d * at
    far = min(sg["lvl"], sg["ext"]) if d > 0 else max(sg["lvl"], sg["ext"])
    st = far - d * max(noise(a, i, d), 0.3 * at)
    risk = min(max(d * (fp - st), 0.8 * at), 3.5 * at)
    return fp - d * risk


def target_of(sg, ds, st, floor):
    en = sg["entry"]; d = sg["dir"]; risk = abs(en - st); dist = 2 * risk
    if sg.get("tgt") is not None: dist = min(dist, abs(sg["tgt"] - en))
    for V in ds["levels"]:
        dd = d * ((V["lo"] if d > 0 else V["hi"]) - en)
        if dd >= floor * risk and dd < dist: dist = dd
    return en + d * dist


def sim(a, i, sg, ds, smode, xmode):
    f = fill(a, i, sg)
    if not f: return None
    k0, fp = f; t, o, h, l, c = a; d = sg["dir"]; at = sg["atr"]
    st = stop_of(smode, a, i, sg, fp); R = d * (fp - st)
    if R <= 0 or R / fp < 0.005: return None
    tp = None
    if xmode in ("base", "fixed", "swing_tp", "beswing"): tp = target_of(sg, ds, st, 0.5)
    hi_ = h if d > 0 else -l; lo_ = l if d > 0 else -h   # в зеркале всё считается как лонг
    s = d * st; e = d * fp; T = None if tp is None else d * tp
    buf = max(noise(a, i, d), 0.25 * at); armed = False; ext = e; cost = e + 0.0009 * fp
    end = min(k0 + 96, len(c) - 1)
    for k in range(k0, end + 1):
        if lo_[k] <= s:
            ex = d * s * (1 - d * SLIP / 100); fo = FS; break
        if T is not None and hi_[k] >= T:
            ex = d * T; fo = FT; break
        if k == end:
            ex = c[k] * (1 - d * SLIP / 100); fo = FS; break
        cl = d * c[k]; ext = max(ext, hi_[k])
        piv = None; j = k - 3     # подтверждённый свинг против сделки (3 свечи с каждой стороны)
        if j > k0 and lo_[j] <= lo_[j - 3:k + 1].min(): piv = float(lo_[j])
        new = s
        if xmode == "base":
            if not armed and hi_[k] >= e + R: armed = True; new = max(s, e + 0.7 * R); ext = hi_[k]
            elif armed: new = max(s, ext - 1.5 * at)
        elif xmode in ("swing", "swing_tp"):
            if piv is not None: new = max(s, piv - buf)
        elif xmode == "beswing":
            if piv is not None and piv > e: new = max(s, min(cost, piv - buf))
        elif xmode == "chand":
            m = max(k - 10, 0); path = np.abs(np.diff(c[m:k + 1])).sum()
            er = abs(c[k] - c[m]) / path if path > 0 else 0.0   # 1 = чистый импульс, 0 = пила
            if ext >= e + R: new = max(s, ext - (1.5 + 2.0 * er) * at)
        if new > s and new < cl: s = new
    net = d * (ex / fp - 1) * 100 - FI - fo
    return net / (R / fp * 100)


def stat(x):
    a = np.array(x); w = a[a > 0]; ls = a[a <= 0]
    return "n=%4d win=%2.0f%% avgR=%+.3f se=%.3f avgW=%.2f avgL=%.2f" % (len(a), 100 * len(w) / len(a), a.mean(), a.std() / math.sqrt(len(a)), w.mean() if len(w) else 0, ls.mean() if len(ls) else 0)


ts = sorted(int(ar[0][i]) for _, ar, sg in D for i, *_ in sg); cut = ts[int(len(ts) * 0.6)]
print("signals", len(ts), "cut", time.strftime("%Y-%m-%d", time.gmtime(cut / 1000)))
for sm in ("base", "struct"):
    for xm in ("base", "fixed", "swing", "swing_tp", "beswing", "chand"):
        res = {"IS": [], "OOS": []}
        for sym, ar, sgs in D:
            for i, sg, ds, ft in sgs:
                r = sim(ar, i, sg, ds, sm, xm)
                if r is not None: res["IS" if ar[0][i] < cut else "OOS"].append(r)
        print("\n== stop=%s exit=%s" % (sm, xm)); print(" IS  " + stat(res["IS"])); print(" OOS " + stat(res["OOS"]), flush=True)


def first_hit(a, k, d, dist):
    t, o, h, l, c = a; p = c[k]
    for j in range(k + 1, min(k + 97, len(c))):
        if (d > 0 and l[j] <= p - dist) or (d < 0 and h[j] >= p + dist): return 0
        if (d > 0 and h[j] >= p + dist) or (d < 0 and l[j] <= p - dist): return 1
    return None


from sys import path as _p
random.seed(1)
def atr_at(a, k):
    t, o, h, l, c = a
    tr = np.maximum(h[k - 99:k + 1] - l[k - 99:k + 1], np.maximum(abs(h[k - 99:k + 1] - c[k - 100:k]), abs(l[k - 99:k + 1] - c[k - 100:k])))
    v = tr[:14].mean()
    for x in tr[14:]: v = (v * 13 + x) / 14
    return float(v)


print("\n== ENTRY EDGE: price goes +N ATR before -N ATR, percent (signal vs random bar, same coin and side)")
for N in (1, 2, 4):
    for part in ("IS", "OOS"):
        real = []; rnd = []
        for sym, ar, sgs in D:
            M = len(ar[4])
            for i, sg, ds, ft in sgs:
                if (ar[0][i] < cut) != (part == "IS"): continue
                r = first_hit(ar, i, sg["dir"], N * sg["atr"])
                if r is not None: real.append(r)
                pool = [k for k in range(999, M - 1) if (ar[0][k] < cut) == (part == "IS")]
                for k in random.sample(pool, min(10, len(pool))):
                    r = first_hit(ar, k, sg["dir"], N * atr_at(ar, k))
                    if r is not None: rnd.append(r)
        p = np.mean(real); q = np.mean(rnd)
        print(" N=%d %-3s signal %.1f%% (n=%d, se %.1f) random %.1f%% (n=%d)" % (N, part, 100 * p, len(real), 100 * math.sqrt(p * (1 - p) / len(real)), 100 * q, len(rnd)), flush=True)
