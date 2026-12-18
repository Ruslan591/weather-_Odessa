# -*- coding: utf-8 -*-
import shutil, py_compile, subprocess, re, os
D = "/opt/trading-bot/fx_live/"; X = "/opt/trading-bot/fx/"
def patch(path, reps):
    s = open(path, encoding="utf-8").read()
    for old, new in reps:
        if new in s: print("ALREADY", os.path.basename(path), old[:50]); continue
        assert s.count(old) == 1, (path, old[:70], s.count(old))
        s = s.replace(old, new)
    open(path, "w", encoding="utf-8").write(s)
for f in (D + "index.html", D + "live_web.py", X + "sk_engine.py", X + "fx_exec.py"):
    if not os.path.exists(f + ".bak_sk4"): shutil.copy(f, f + ".bak_sk4")

# 1. sk_engine: closed keeps level/line
patch(X + "sk_engine.py", [('"why": why, "rg": round(rg, 3)', '"why": why, "lvl": p.get("lvl"), "t_ev": p.get("t_ev"), "line": (p.get("draw") or {}).get("line"), "rg": round(rg, 3)')])
py_compile.compile(X + "sk_engine.py", doraise=True)

# 2. live_web: sigs for chart (open t_in + closed), feed ids
patch(D + "live_web.py", [
 ('"fp": p.get("fp"), "armed": p.get("armed")})', '"fp": p.get("fp"), "t_in": p.get("t_in"), "armed": p.get("armed")})'),
 ('return {"d": d, "tf": tf, "sigs": sigs[:6]}',
  'sigs = sigs[:6]\n    for x in [z for z in (T.get("closed") or []) if z["sym"] == base][-8:]:\n'
  '        sigs.append({"id": x["id"], "st": "closed", "sc": x["sc"], "dir": x["dir"], "entry": x["entry"], "stop": x["stop0"], "tp": x["tp"], "t_sig": x["t_sig"], "t_in": x["t_in"], "t_out": x["t_out"], "exit": x["exit"], "rn": x["rn"], "lvl": x.get("lvl"), "t_ev": x.get("t_ev"), "line": x.get("line")})\n'
  '    return {"d": d, "tf": tf, "sigs": sigs}'),
 ('"st": "pend", "entry": p["entry"]', '"st": "pend", "id": p["id"], "entry": p["entry"]'),
 ('"st": "open", "entry": p["fp"]', '"st": "open", "id": p["id"], "entry": p["fp"]'),
 ('"st": "closed", "entry": x["entry"]', '"st": "closed", "id": x["id"], "t_out": x["t_out"], "exit": x["exit"], "entry": x["entry"]'),
])
py_compile.compile(D + "live_web.py", doraise=True)

# 3. index.html: skOpen with closed, no false 'closed' note, markers
OLD_SK = "function skOpen(tf,sym,side){openChart({kind:'watch',sid:'sk'+sym,sym:sym+'USDT',side:side});const t2=({'2h':'1h'})[tf]||tf;if(CH&&IVMS[t2]&&CH.iv!==t2){CH.iv=t2;CH.cs=[];fitView();buildChartHead();reqCandles()}}"
NEW_SK = ("function skOpen(tf,sym,side,f){const t2=({'2h':'1h'})[tf]||tf;"
 "if(f&&f.st==='closed'&&f.t_out){openChart({kind:'watch',sid:'sk'+sym,sym:sym+'USDT',side:side,closed:1,t_in:f.t,t_out:f.t_out,entry:f.entry,exit:f.exit,stop:f.stop,stop0:f.stop,tp:f.tp,reason:f.why||'',net_pct:(f.exit/f.entry-1)*(f.dir>0?1:-1)*100,r_mult:f.r,isSK:1,iv:IVMS[t2]?t2:'5m'});return}"
 "openChart({kind:'watch',sid:'sk'+sym,sym:sym+'USDT',side:side,isSK:1});if(CH&&IVMS[t2]&&CH.iv!==t2){CH.iv=t2;CH.cs=[];fitView();buildChartHead();reqCandles()}}")
MARK = ("  for(const G of (CH.sk.sigs||[])){if(!G.t_in||(G.entry==null&&G.fp==null))continue;const col=G.dir>0?'#43a047':'#e53935',pe=(G.st==='closed'||G.fp==null)?G.entry:G.fp;"
 "const xi=X(Math.floor(G.t_in/iv)*iv)+bw/2,yi=Y(pe),sg_=G.dir>0?1:-1;c.fillStyle=col;c.strokeStyle='#fff';c.lineWidth=1;c.setLineDash([]);c.beginPath();c.moveTo(xi,yi);c.lineTo(xi-6,yi+10*sg_);c.lineTo(xi+6,yi+10*sg_);c.closePath();c.fill();c.stroke();c.fillStyle='#fff';c.fillText('вход',xi+8,yi+(sg_>0?10:-3));\n"
 "   if(G.st==='closed'&&G.t_out&&G.exit!=null){const xo=X(Math.floor(G.t_out/iv)*iv)+bw/2,yo=Y(G.exit),win=G.rn>0,cc=win?'#26a69a':'#ef5350';c.strokeStyle=cc;c.lineWidth=1.5;c.beginPath();c.moveTo(xi,yi);c.lineTo(xo,yo);c.stroke();c.fillStyle=cc;c.beginPath();c.arc(xo,yo,5,0,6.3);c.fill();c.strokeStyle='#fff';c.lineWidth=1;c.stroke();c.fillStyle='#fff';c.fillText('выход '+(G.rn>=0?'+':'')+G.rn+'R',Math.max(4,Math.min(xo+8,pw-80)),yo-6)}}\n"
 "  c.restore()}catch(e){}}\n  if(CH.rg){let ly=0;")
patch(D + "index.html", [
 (OLD_SK, NEW_SK),
 ("rw.onclick=()=>skOpen(f.tf,f.sym,f.dir>0?'long':'short')", "rw.onclick=()=>skOpen(f.tf,f.sym,f.dir>0?'long':'short',f)"),
 ("if(CH.gone)f='Эта позиция", "if(CH.gone&&!CH.isSK)f='Эта позиция"),
 ("for(const G of (CH.sk.sigs||[])){const col=G.dir>0?'#43a047':'#e53935';c.lineWidth=2.4;", "for(const G of (CH.sk.sigs||[])){if(G.st==='closed')continue;const col=G.dir>0?'#43a047':'#e53935';c.lineWidth=2.4;"),
 ("  c.restore()}catch(e){}}\n  if(CH.rg){let ly=0;", MARK),
])

# 4. fx_exec: quote check before sending the limit order
FIX = '''                    try:
                        _sq = api.call("GET", "/api/v1/accounts/%s/instruments/%s/quote" % (acc, t))[1]; _q = (_sq.get("data") if isinstance(_sq, dict) else None) or {}
                        _bid, _ask = float(_q.get("bid_price") or 0), float(_q.get("ask_price") or 0)
                    except Exception: _bid = _ask = 0.0
                    if _bid and _ask and live_ok():                                  # FIXQ1218: лимит на рынке/вплотную: сдвиг на мин. дистанцию или рынок (если не хуже плана)
                        _pip = 0.01 if t.endswith("JPY") else 0.0001; _md = 0.5 * _pip + sp["tick"]; _px = form["price"]; _sl = form["stop_loss"]; _tpx = form["take_profit"]; _act = None
                        if side == "sell":
                            if _px <= _bid: _act = "mkt" if (_sl - _bid >= 2 * _pip and _bid - _tpx >= 2 * _pip) else "skip"
                            elif _px - _bid < _md: form["price"] = rnd(_bid + _md, sp["tick"]); _act = "shift"
                        else:
                            if _px >= _ask: _act = "mkt" if (_ask - _sl >= 2 * _pip and _tpx - _ask >= 2 * _pip) else "skip"
                            elif _ask - _px < _md: form["price"] = rnd(_ask - _md, sp["tick"]); _act = "shift"
                        if _act: log("QUOTE-FIX %s %s %s bid %s ask %s plan %s -> %s %s" % (k, t, side, _bid, _ask, _px, _act, form["price"]))
                        if _act == "skip": M[k] = {"state": "failed", "t": time.time(), "form": form, "err": "skip: market past stop or target"}; continue
                        if _act == "mkt": form["type"] = "market"
'''
patch(X + "fx_exec.py", [
 ('                    if not live_ok(): log("DRY:', FIX + '                    if not live_ok(): log("DRY:'),
 ('api.call("POST", "/api/v1/accounts/%s/orders" % acc, form)', 'api.call("POST", "/api/v1/accounts/%s/orders" % acc, {kk: vv for kk, vv in form.items() if not (form.get("type") == "market" and kk in ("price", "expiration"))})'),
])
py_compile.compile(X + "fx_exec.py", doraise=True)

# JS syntax check
s = open(D + "index.html", encoding="utf-8").read()
m = re.findall(r'<script[^>]*>(.*?)</script>', s, re.S); open("/tmp/chk2.js", "w").write(max(m, key=len))
print("node:", subprocess.run(["node", "--check", "/tmp/chk2.js"], capture_output=True, text=True).returncode)
print("PATCH_OK")
