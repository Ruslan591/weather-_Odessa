import sys
d = sys.argv[1]
pw = d + "/live_web.py"; ph = d + "/index.html"
s = open(pw, encoding="utf-8").read(); h = open(ph, encoding="utf-8").read()
if "SHLIVE_V1" in s or "SHLIVE_V1" in h:
    print("ALREADY"); sys.exit(0)
# ---- server: current stop / BE / lock of open shadows
a = '        r["cfs"] = cf.get("status") if st == "filtered" else None'
assert s.count(a) == 1, "a"
i = s.index(a); j = s.index("\n", i)
s = s[:j + 1] + '        if cl and not done: r["stop_now"] = cl.get("stop"); r["armed"] = cl.get("armed"); r["be"] = cl.get("be_px"); r["lock"] = cl.get("lock_px")   # SHLIVE_V1: живой стоп тени для графика\n' + s[j + 1:]
b = 'if y["status"] == "open"][:6]'
assert s.count(b) == 1, "b"
s = s.replace(b, 'if y["status"] == "open" or (y["status"] == "filtered" and y.get("cfs") not in (None, "closed"))][:8]')
# ---- page: row click opens a LIVE chart for gate/open/conditional-running shadows
c = "r.onclick=()=>openChart({id:'S'+p.id,sh:1,sym:p.sym,side:p.side,entry:p.entry,exit:p.exit,stop:p.stop,tp:p.tp,t_in:p.t_in,t_out:p.t_out||Date.now(),"
assert h.count(c) == 1, "c"
h = h.replace(c, "const lv_=p.status==='gate'||p.status==='open'||(p.status==='filtered'&&cfRun(p));/*SHLIVE_V1*/r.onclick=()=>openChart({id:'S'+p.id,sh:1,kind:lv_?'sh':undefined,sid:p.id,sym:p.sym,side:p.side,entry:p.entry,exit:p.exit,stop:lv_&&p.stop_now?p.stop_now:p.stop,stop0:p.stop,be:lv_?p.be:undefined,lock:lv_?p.lock:undefined,tp:p.tp,t_in:p.t_in,t_out:lv_?null:(p.t_out||Date.now()),")
e = "closed:1,ch:p.ch,ev:p.ev});"
assert h.count(e) == 1, "e"
h = h.replace(e, "closed:lv_?0:1,ch:p.ch,ev:p.ev});")
f = "CH.closed||CH.pos?'вход':'вход (ордер)'"
assert h.count(f) == 1, "f"
h = h.replace(f, "CH.closed||CH.pos||CH.sh?'вход':'вход (ордер)'")
g = "else if(CH.kind==='watch'){const w=(st.watch||[]).find(x=>x.id===CH.sid);if(w){CH.line_px=w.lp;if(w.ch)CH.ch=w.ch;CH.gone=0}else CH.gone=1}\n}"
assert h.count(g) == 1, "g"
sh_branch = """else if(CH.kind==='watch'){const w=(st.watch||[]).find(x=>x.id===CH.sid);if(w){CH.line_px=w.lp;if(w.ch)CH.ch=w.ch;CH.gone=0}else CH.gone=1}
  else if(CH.kind==='sh'){const x=(S.sh||[]).find(z=>z.id===CH.sid);     // тень: линии, стоп и события из живого состояния
    if(!x)CH.gone=1;
    else{CH.gone=0;
      if(x.t_out){      // тень закрылась, пока график открыт: переходим в режим закрытой сделки
        Object.assign(CH,{kind:null,closed:1,entry:x.entry,exit:x.exit,t_in:x.t_in,t_out:x.t_out,stop:x.stop,stop0:null,be:null,lock:null,net_pct:x.net_pct,r_mult:x.status==='filtered'?x.cf_r:x.r_mult,ev:x.ev,reason:'👻 тень '+(x.tf||'')+', '+(x.status==='filtered'?'без фильтра, ':'')+(SH_RU[x.reason]||x.reason||'')});
        CH.cs=[];fitView();buildChartHead();reqCandles()}
      else{Object.assign(CH,{entry:x.entry,stop:x.stop_now||x.stop,stop0:x.stop,tp:x.tp,be:x.be,lock:x.lock,t_in:x.t_in,ev:x.ev});if(x.ch)CH.ch=x.ch}}}
}"""
h = h.replace(g, sh_branch)
k = "  $('#ch_f').textContent=f+(CH.closed?'':v.follow?"
assert h.count(k) == 1, "k"
h = h.replace(k, "  if(CH.sh&&!CH.closed&&pc!=null&&e!=null&&CH.stop!=null){const s_=CH.side==='long'?1:-1,rk_=Math.abs(e-(CH.stop0||CH.stop));if(rk_>0)f+=' · '+sg((pc-e)*s_/rk_,2)+' R · стоп '+fp(CH.stop)+(CH.stop0&&CH.stop0!==CH.stop?' (подтянут)':'')+(CH.be?' · БУ '+fp(CH.be):'')}\n" + k)
open(pw, "w", encoding="utf-8").write(s); open(ph, "w", encoding="utf-8").write(h)
print("PATCHED")
