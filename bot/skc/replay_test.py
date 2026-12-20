# -*- coding: utf-8 -*-
"""Диагностика: прогон логики skc_engine по последним ~1000 свечам нескольких монет во временный каталог (карточку и страницу не трогает). Запуск: SKC_DIR=/tmp/skct python replay_test.py [монеты]"""
import os, sys, time
os.environ.setdefault("SKC_DIR", "/tmp/skct")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import skc_engine as E
C = E.cfg(); now = int(time.time() * 1000)
coins = sys.argv[1:] or E.pairs(C)[:12]
S = {"seq": 0, "coins": {}, "closed": [], "t0": 0}
tot = 0
for sym in coins:
    try: arr = E.bars(sym, now, C["lag_ms"])
    except Exception as e: print(sym, "err", repr(e)[:80]); continue
    if arr is None: continue
    t, o, h, l, c = arr; M = len(c); cs = S["coins"].setdefault(sym, {"last": 0, "pend": [], "open": [], "seen": {}}); n = 0
    for i in range(200, M):
        E.manage_bar(S, cs, C, sym, t, o, h, l, c, i)
        for sg in E.sk.signals(sym, t[:i + 1], o[:i + 1], h[:i + 1], l[:i + 1], c[:i + 1], E.TM, i=i):
            if sg["key"] in cs["seen"]: continue
            cs["seen"][sg["key"]] = int(t[i])
            snap = E.snapshot(sym, t[:i + 1], o[:i + 1], h[:i + 1], l[:i + 1], c[:i + 1], sg)
            pl = E.plan(sg, snap.get("ds"), C)
            if pl is None: continue
            st, tp = pl
            if abs(sg["entry"] - st) / sg["entry"] * 100.0 < C["min_risk_pct"]: continue
            S["seq"] += 1; n += 1
            cs["pend"].append({"id": S["seq"], "key": sg["key"], "sym": sym, "sc": sg["sc"], "dir": sg["dir"], "entry": sg["entry"], "stop": st, "tp": tp, "tgt": sg["tgt"], "atr": sg["atr"], "planR": sg["planR"], "t_sig": int(t[i]), "status": "pend", "sk": snap})
    print(sym, "bars", M, "signals", n, flush=True); tot += n
cl = S["closed"]; w = [x for x in cl if x["net_pct"] > 0]
print("TOTAL signals", tot, "closed", len(cl), "wins", len(w), "sumR %.2f" % sum(x["r_mult"] for x in cl), "avgR %.3f" % (sum(x["r_mult"] for x in cl) / max(1, len(cl))))
from collections import Counter
print("by reason", Counter(x["reason"] for x in cl), "by sc", Counter(x["sc"] for x in cl))
