# -*- coding: utf-8 -*-
"""Панель 18111: события сопровождения (частичная цель, БУ, перенос стопа) на графике закрытых и холостых теней.
Раньше брались только из it.ev, а у сделок без фильтра (cf) и части закрытых ev пуст: события лежат в cf.tl / cf.parts."""
import shutil, time, sys
D = "/opt/trading-bot/live/"; ts = time.strftime("%Y%m%d%H%M%S")
def patch(fn, pairs):
    s = open(D + fn, encoding="utf-8").read()
    shutil.copy(D + fn, D + fn + ".bak_cfev_" + ts)
    for a, b in pairs:
        if s.count(a) != 1: print("MISS", fn, s.count(a), a[:60]); sys.exit(1)
        s = s.replace(a, b)
    open(D + fn, "w", encoding="utf-8").write(s)
FUNC = '''def _cf_ev(c):
    """События сопровождения из полей позиции (tl: БУ, старт трейла, подтяжка стопа; parts: частичные закрытия), если it.ev пуст."""
    out = []
    if not isinstance(c, dict): return out
    for e in c.get("tl") or []:
        if e.get("k") in ("be", "trail_start", "stop") and isinstance(e.get("new"), (int, float)): out.append({"t": e.get("t"), "k": e["k"], "old": e.get("old"), "new": e["new"]})
    for q in c.get("parts") or []:
        out.append({"t": q.get("t"), "k": "tp1", "px": q.get("px"), "frac": q.get("frac")})
    out.sort(key=lambda x: x.get("t") or 0)
    return out


def build_shadow():'''
patch("live_web.py", [("def build_shadow():", FUNC), ('"ev": _evc(i.get("ev"))', '"ev": _evc(i.get("ev") or _cf_ev(cl))')])
patch("index.html", [("tp_ext:['+','#2ebd85']}", "tp_ext:['+','#2ebd85'],stop:['\u2191','#f6465d']}"),
                     ("['be','be2','sr','swing','mgr_ladder'].includes(e.k)", "['be','be2','sr','swing','mgr_ladder','stop'].includes(e.k)")])
print("patched")
