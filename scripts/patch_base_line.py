# -*- coding: utf-8 -*-
"""Панель 18111: линия «база» (цена безубытка всей сделки после частичных закрытий, с комиссиями) и убраны подписи вход/выход над свечами."""
import shutil, time, sys
D = "/opt/trading-bot/live/"; ts = time.strftime("%Y%m%d%H%M%S")
def patch(fn, pairs):
    s = open(D + fn, encoding="utf-8").read()
    for a, b in pairs:
        if s.count(a) != 1: print("MISS", fn, s.count(a), a[:70]); sys.exit(1)
    shutil.copy(D + fn, D + fn + ".bak_base_" + ts)
    for a, b in pairs: s = s.replace(a, b)
    open(D + fn, "w", encoding="utf-8").write(s)
ADD = '''_FEE_OUT = 0.05   # % taker на выходе остатка (как pos.FEE); проскальзывание SLIP в базу не входит


def _add_base(ev, c):
    """Базовая цена остатка после каждого частичного закрытия, с комиссиями: цена выхода остатка по рынку/стопу, при которой итог сделки в журнале = 0.
    Как на Bitfinex: (затраты - выручка) / остаток; формула по pos.close: parts_c + rem*(side*(X/entry-1)*100 - (fee_in + fee_out)) = 0."""
    try:
        parts = sorted((c or {}).get("parts") or [], key=lambda q: q.get("t") or 0)
        if not parts: return ev
        side = 1 if c.get("side") == "long" else -1
        fi = c.get("fee_in", 0.05); cum = 0.0; rem = 1.0; bases = []
        for q in parts:
            cum += q.get("contrib_pct") or 0; rem -= q.get("frac") or 0
            if rem <= 1e-9: break
            bases.append(c["entry"] * (1 + side * (fi + _FEE_OUT - cum / rem) / 100))
        k = 0
        for e in ev:
            if e.get("k") == "tp1" and k < len(bases): e["base"] = bases[k]; k += 1
    except Exception: pass
    return ev


def build_shadow():'''
patch("live_web.py", [
 ('"stop_from", "stop_to", "n")', '"stop_from", "stop_to", "n", "base")'),
 ("def build_shadow():", ADD),
 ('"ev": _evc(i.get("ev") or _cf_ev(cl))', '"ev": _add_base(_evc(i.get("ev") or _cf_ev(cl)), cl)')])
patch("index.html", [
 ("c.fillStyle='#8b94a7';c.fillText(tt[1],Math.min(x+3,pw-30),PT+10);", "c.fillStyle='#8b94a7';"),
 ("const sp=[[CH.t_in,st]],tpp=[[CH.t_in,tg]];", "const sp=[[CH.t_in,st]],tpp=[[CH.t_in,tg]],bsp=[[CH.t_in,CH.entry]];"),
 ("for(const e of evs){if(['be','be2','sr','swing','mgr_ladder','stop'].includes(e.k)&&e.new!=null)", "for(const e of evs){if(e.k==='tp1'&&e.base!=null)bsp.push([e.t,e.base]);if(['be','be2','sr','swing','mgr_ladder','stop'].includes(e.k)&&e.new!=null)"),
 ("sp.push([te,st]);tpp.push([te,tg]);", "sp.push([te,st]);tpp.push([te,tg]);bsp.push([te,bsp[bsp.length-1][1]]);"),
 ("if(tpp.length>2)stepL(tpp,'#2ebd85');", "if(tpp.length>2)stepL(tpp,'#2ebd85');if(bsp.length>2)stepL(bsp,'#26c6da');"),
 ("add(CH.lock,'#8b94a7','\\u043b\\u043e\\u043a',1);", "add(CH.lock,'#8b94a7','\\u043b\\u043e\\u043a',1);{const bl=(CH.ev||[]).filter(e=>e&&e.k==='tp1'&&e.base!=null).pop();add(bl?bl.base:null,'#26c6da','\\u0431\\u0430\\u0437\\u0430',1);}")])
print("patched")
