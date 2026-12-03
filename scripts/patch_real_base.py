# -*- coding: utf-8 -*-
"""Панель 18111: события сопровождения и линия «база» для живых позиций и закрытых сделок реального счёта (parts -> tp1 с базой, stop_hist -> подтяжки стопа)."""
import shutil, time, sys
D = "/opt/trading-bot/live/"; ts = time.strftime("%Y%m%d%H%M%S")
def patch(fn, pairs):
    s = open(D + fn, encoding="utf-8").read()
    for a, b in pairs:
        if s.count(a) != 1: print("MISS", fn, s.count(a), a[:80]); sys.exit(1)
    shutil.copy(D + fn, D + fn + ".bak_real_" + ts)
    for a, b in pairs: s = s.replace(a, b)
    open(D + fn, "w", encoding="utf-8").write(s)
FUNC = '''def _real_ev(p):
    """События реальной позиции для графика: частичные закрытия (parts, с базой) и перенос стопа (stop_hist)."""
    out = []
    try:
        for q in p.get("parts") or []:
            out.append({"t": q.get("t"), "k": "tp1", "px": q.get("px"), "frac": q.get("frac")})
        for h in p.get("stop_hist") or []:
            if isinstance(h.get("to"), (int, float)): out.append({"t": h.get("t"), "k": "stop", "old": h.get("from"), "new": h["to"]})
        out.sort(key=lambda x: x.get("t") or 0)
        return _add_base(out, p) or None
    except Exception: return None


def build_shadow():'''
patch("live_web.py", [
 ("def build_shadow():", FUNC),
 ('ch=CHANS.get(p.get("order_id"))) for p in (s.get("open") or [])]', 'ch=CHANS.get(p.get("order_id")), ev=_real_ev(p)) for p in (s.get("open") or [])]'),
 ('out = [{k: p.get(k) for k in CLOSED_F} for p in (c or []) if p.get("t_out")]', 'out = [dict({k: p.get(k) for k in CLOSED_F}, ev=_real_ev(p)) for p in (c or []) if p.get("t_out")]')])
patch("index.html", [
 ("R:p.R,t_in:p.t_in,gone:0});", "R:p.R,t_in:p.t_in,ev:p.ev,gone:0});"),
 ("ch:p.ch,oid:p.order_id,pos:1});", "ch:p.ch,ev:p.ev,oid:p.order_id,pos:1});"),
 ("reason:p.reason,net_pct:p.net_pct,r_mult:p.r_mult,closed:1});", "reason:p.reason,net_pct:p.net_pct,r_mult:p.r_mult,ev:p.ev,closed:1});")])
print("real patched")
