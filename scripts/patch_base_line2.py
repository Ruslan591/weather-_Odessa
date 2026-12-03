# -*- coding: utf-8 -*-
"""Часть 2 (index.html): линия «база» ступенькой + подпись справа, убраны подписи вход/выход над свечами."""
import shutil, time, sys
D = "/opt/trading-bot/live/"; ts = time.strftime("%Y%m%d%H%M%S")
s = open(D + "index.html", encoding="utf-8").read()
pairs = [
 ("c.fillStyle='#8b94a7';c.fillText(tt[1],Math.min(x+3,pw-30),PT+10);", "c.fillStyle='#8b94a7';"),
 ("const sp=[[CH.t_in,st]],tpp=[[CH.t_in,tg]];", "const sp=[[CH.t_in,st]],tpp=[[CH.t_in,tg]],bsp=[[CH.t_in,CH.entry]];"),
 ("for(const e of evs){if(['be','be2','sr','swing','mgr_ladder','stop'].includes(e.k)&&e.new!=null)", "for(const e of evs){if(e.k==='tp1'&&e.base!=null)bsp.push([e.t,e.base]);if(['be','be2','sr','swing','mgr_ladder','stop'].includes(e.k)&&e.new!=null)"),
 ("sp.push([te,st]);tpp.push([te,tg]);", "sp.push([te,st]);tpp.push([te,tg]);bsp.push([te,bsp[bsp.length-1][1]]);"),
 ("if(tpp.length>2)stepL(tpp,'#2ebd85');", "if(tpp.length>2)stepL(tpp,'#2ebd85');if(bsp.length>2)stepL(bsp,'#26c6da');"),
 ("add(CH.lock,'#8b94a7','лок',1);", "add(CH.lock,'#8b94a7','лок',1);{const bl=(CH.ev||[]).filter(e=>e&&e.k==='tp1'&&e.base!=null).pop();add(bl?bl.base:null,'#26c6da','база',1);}")]
for a, b in pairs:
    if s.count(a) != 1: print("MISS", s.count(a), a[:70]); sys.exit(1)
shutil.copy(D + "index.html", D + "index.html.bak_base_" + ts)
for a, b in pairs: s = s.replace(a, b)
open(D + "index.html", "w", encoding="utf-8").write(s); print("index patched")
