# -*- coding: utf-8 -*-
"""SKC: MFE/MAE/время жизни, LONG/SHORT, типы сетапов, ранний тейк. Кэш сигналов /tmp/skc_study_6000.pkl; запускать в каталоге со study.py.
MFE/MAE считаются до исходного стопа или 96 свечей, без БУ и трейла. Внутри свечи стоп раньше цели."""
import time, math, pickle
import numpy as np
import study as S
E = S.E
C = E.cfg(); C.update({"gate_htf": False, "gate_knife_atr": 0.0, "gate_room_r": 0.0, "be_mode": "touch"})
D = [d for d in pickle.load(open("/tmp/skc_study_6000.pkl", "rb")) if d[1] is not None]
ts = sorted(int(a[0][i]) for _, a, sg in D for i, *_ in sg); cut = ts[int(len(ts) * 0.6)]
R = []
for sym, a, sgs in D:
    t, o, h, l, c = a
    for i, sg, ds, ft in sgs:
        pl = E.plan(sg, ds, C)
        if pl is None: continue
        st = pl[0]; d = sg["dir"]; en = sg["entry"]; at = sg["atr"]
        if abs(en - st) / en < 0.005: continue
        f = None
        for k in range(i + 1, min(i + 4, len(c))):
            if k > i + 1 and d * (c[k - 1] - en) / at > 0.5: break
            if d * (o[k] - en) <= 0: f = (k, float(o[k]), True); break
            if (d > 0 and l[k] <= en) or (d < 0 and h[k] >= en): f = (k, en, False); break
        if not f: continue
        k0, fp, at_open = f; r0 = d * (fp - st)
        if r0 <= 0: continue
        cost = lambda out: (0.02 + (0.02 if out == "tp" else 0.07)) / 100 * fp / r0
        mfe = 0.0; mae = 0.0; t1 = None; tstop = None; tpk = 0; tp = {1.0: None, 1.2: None, 2.0: None}; dead = False
        end = min(k0 + 96, len(c) - 1)
        for k in range(k0, end + 1):
            fav = d * ((h[k] if d > 0 else l[k]) - fp) / r0; adv = -d * ((l[k] if d > 0 else h[k]) - fp) / r0
            if k == k0 and not at_open: fav = d * (c[k] - fp) / r0   # хай свечи лимитного входа мог быть до входа
            if adv >= 1: tstop = k - k0; mae = 1.0; break
            mae = max(mae, adv)
            if fav > mfe: mfe = fav; tpk = k - k0
            if t1 is None and fav >= 1: t1 = k - k0
            for x in tp:
                if tp[x] is None and fav >= x: tp[x] = x - cost("tp")
        for x in tp:
            if tp[x] is None: tp[x] = (-1.0 if tstop is not None else d * (c[end] - fp) / r0) - cost("sl")
        base = S.trade(sym, a, i, sg, ds, ft, C)
        R.append(dict(part="IS" if t[i] < cut else "OOS", d=d, sc=sg["sc"], kind=sg["kind"], mfe=mfe, mae=mae, t1=t1, tstop=tstop, tpk=tpk, tp1=tp[1.0], tp12=tp[1.2], tp2=tp[2.0], base=base))


def line(name, x):
    if not x: return
    m = np.array([r["mfe"] for r in x]); b = [r["base"] for r in x if r["base"] is not None]
    av = lambda k: float(np.mean([r[k] for r in x]))
    print("%-16s n=%4d reach +0.5R %2.0f%% +1R %2.0f%% +1.2R %2.0f%% +2R %2.0f%% +3R %2.0f%% | avgR base %+.3f tp1.0 %+.3f tp1.2 %+.3f tp2 %+.3f se %.3f" % (
        name, len(x), *(100 * (m >= v).mean() for v in (0.5, 1, 1.2, 2, 3)), float(np.mean(b)), av("tp1"), av("tp12"), av("tp2"), np.std(b) / math.sqrt(len(b))), flush=True)


print("trades", len(R), "cut", time.strftime("%Y-%m-%d", time.gmtime(cut / 1000)))
print("random walk benchmark: +0.5R 67% +1R 50% +1.2R 45% +2R 33% +3R 25%")
for part in ("IS", "OOS"):
    x = [r for r in R if r["part"] == part]
    print("\n== " + part); line("all", x)
    line("LONG", [r for r in x if r["d"] > 0]); line("SHORT", [r for r in x if r["d"] < 0])
    for sc, n in (("A", "A bounce long"), ("C", "C bounce short"), ("D", "D break long"), ("B", "B break short")): line(n, [r for r in x if r["sc"] == sc])
    for k in ("line", "lev"): line("kind " + k, [r for r in x if r["kind"] == k])
    q = lambda v: " ".join("p%d=%.2f" % (p, np.percentile(v, p)) for p in (25, 50, 75, 90))
    print("MFE R  ", q([r["mfe"] for r in x])); print("MAE R  ", q([r["mae"] for r in x]))
    print("bars(30m) to stop ", q([r["tstop"] for r in x if r["tstop"] is not None]), "stopped %.0f%%" % (100 * np.mean([r["tstop"] is not None for r in x])))
    print("bars to +1R       ", q([r["t1"] for r in x if r["t1"] is not None]))
    print("bars to MFE peak  ", q([r["tpk"] for r in x]))
    lose = [r["mfe"] for r in x if r["tstop"] is not None]
    print("stopped trades: MFE before stop", q(lose), "reached +1R %.0f%%" % (100 * np.mean([v >= 1 for v in lose])))
print("\ncoins buy-and-hold, median %:")
for part in ("IS", "OOS"):
    v = []
    for _, a, _s in D:
        m = (a[0] >= ts[0]) & ((a[0] < cut) if part == "IS" else (a[0] >= cut))
        if m.sum() > 100: v.append(100 * (a[4][m][-1] / a[4][m][0] - 1))
    print(" %s %+.1f (up %d of %d)" % (part, np.median(v), sum(x > 0 for x in v), len(v)))
