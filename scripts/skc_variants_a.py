# -*- coding: utf-8 -*-
"""Диагностика: сравнение вариантов цели и стопа SK 30m на последних ~1000 свечах всех монет карточки.
Сигналы считаются один раз, затем для каждого варианта сделки ведутся логикой skc_engine.manage_bar. Карточку и страницу не трогает.
Запуск: SKC_DIR=/tmp/skct python skc_variants_a.py"""
import os, sys, time
os.environ.setdefault("SKC_DIR", "/tmp/skct")
sys.path.insert(0, "/opt/trading-bot/skc")
import skc_engine as E
from collections import Counter
C0 = E.cfg(); now = int(time.time() * 1000)
coins = E.pairs(C0); data = {}; sigs = {}
for sym in coins:
    try: arr = E.bars(sym, now, C0["lag_ms"])
    except Exception as e: print(sym, "err", repr(e)[:80], flush=True); continue
    if arr is None: continue
    t, o, h, l, c = arr; M = len(c); seen = set(); lst = {}
    for i in range(200, M):
        for sg in E.sk.signals(sym, t[:i + 1], o[:i + 1], h[:i + 1], l[:i + 1], c[:i + 1], E.TM, i=i):
            if sg["key"] in seen: continue
            seen.add(sg["key"]); lst.setdefault(i, []).append(sg)
    data[sym] = arr; sigs[sym] = lst
    print("sig", sym, M, sum(len(v) for v in lst.values()), flush=True)

def run(name, mkstop, mktp, over=None):
    C = dict(C0); C.update(over or {}); closed = []; n = 0
    for sym, arr in data.items():
        t, o, h, l, c = arr; M = len(c)
        cs = {"last": 0, "pend": [], "open": [], "seen": {}}; S = {"seq": 0, "coins": {sym: cs}, "closed": []}
        for i in range(200, M):
            E.manage_bar(S, cs, C, sym, t, o, h, l, c, i)
            for sg in sigs[sym].get(i, []):
                st = mkstop(sg); en = sg["entry"]; d = sg["dir"]
                if (d > 0 and st >= en) or (d < 0 and st <= en): continue
                if abs(en - st) / en * 100.0 < C["min_risk_pct"]: continue
                n += 1
                cs["pend"].append({"id": n, "key": sg["key"], "sym": sym, "sc": sg["sc"], "dir": d, "entry": en, "stop": st, "tp": mktp(sg, st), "tgt": sg["tgt"], "atr": sg["atr"], "planR": sg["planR"], "t_sig": int(t[i]), "status": "pend", "sk": {}})
        closed += S["closed"]
    w = [x for x in closed if x["net_pct"] > 0]; s = sum(x["r_mult"] for x in closed); k = max(1, len(closed))
    print("%-34s sig %3d closed %3d win %2.0f%% sumR %7.2f avgR %6.3f %s" % (name, n, len(closed), 100.0 * len(w) / k, s, s / k, dict(Counter(x["reason"] for x in closed))), flush=True)
    return closed

orig = lambda sg: sg["stop"]
lvl = lambda k: (lambda sg: sg["lvl"] - sg["dir"] * k * sg["atr"])
tp2 = lambda sg, st: sg["entry"] + sg["dir"] * 2.0 * abs(sg["entry"] - st)
tpk = lambda k: (lambda sg, st: sg["entry"] + sg["dir"] * k * abs(sg["entry"] - st))
tgt = lambda sg, st: sg["tgt"]
tmin = lambda sg, st: sg["entry"] + sg["dir"] * min(2.0 * abs(sg["entry"] - st), abs(sg["tgt"] - sg["entry"]))
print("=== ЦЕЛЬ (стоп как сейчас)")
run("base: стоп сейчас, цель 2R", orig, tp2)
run("цель = ориентир", orig, tgt)
run("цель = min(2R, ориентир)", orig, tmin)
run("цель 1.5R", orig, tpk(1.5))
run("цель 1R", orig, tpk(1.0))
print("=== СТОП за линией/уровнем сигнала")
for k in (0.3, 0.5, 1.0):
    run("стоп за уровнем +%.1f ATR, цель 2R" % k, lvl(k), tp2)
    run("стоп за уровнем +%.1f ATR, цель min" % k, lvl(k), tmin)
print("DONE", flush=True)
