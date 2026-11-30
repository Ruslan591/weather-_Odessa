# -*- coding: utf-8 -*-
"""tl_log.py -- журнал событий позиции с меткой времени бота. pos.step оборачивается (см. patch_tllog.py): после каждой свечи сравниваются состояния до и после, новые события (БУ, трейл, частичная цель, подтягивание стопа, закрытие) пишутся в p["tl"] с метками: t = закрытие свечи (мс), ts = момент, когда бот это обработал (мс). Удалить файл -> pos работает как раньше."""
import time
CAP = 40


def snap(p):
    return (p.get("stop"), bool(p.get("armed")), bool(p.get("trail_act")), bool(p.get("tp1_done")), bool(p.get("be2_done")), p.get("status"), float(p.get("rem") or 1.0))


def events(p, b):
    """События между состоянием b (snap до step) и текущим p: [(kind, old, new)]."""
    a = snap(p); ev = []
    be = a[1] and not b[1]; tr = a[2] and not b[2]; t1 = a[3] and not b[3]; b2 = a[4] and not b[4]
    if be: ev.append(("be", b[0], a[0]))
    if tr: ev.append(("trail_start", b[0], a[0]))
    if t1: ev.append(("tp1", b[6], a[6]))
    if b2: ev.append(("be2", b[0], a[0]))
    if a[0] != b[0] and not (be or tr or b2): ev.append(("stop", b[0], a[0]))
    if a[5] == "closed" and b[5] != "closed": ev.append(("close", p.get("exit"), p.get("reason")))
    return ev


def diff(p, b, k):
    ev = events(p, b)
    if not ev: return
    ts = int(time.time() * 1000); tc = int(k[0]) + 60000; L = p.setdefault("tl", [])
    for kind, old, new in ev: L.append({"ts": ts, "t": tc, "k": kind, "old": old, "new": new, "hi": float(k[2]), "lo": float(k[3]), "c": float(k[4])})
    if len(L) > CAP: del L[:len(L) - CAP]
