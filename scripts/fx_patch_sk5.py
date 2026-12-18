# -*- coding: utf-8 -*-
import shutil, py_compile, subprocess, re, os
D = "/opt/trading-bot/fx_live/"
def patch(path, reps):
    s = open(path, encoding="utf-8").read()
    for old, new in reps:
        if new in s: print("ALREADY", old[:40]); continue
        assert s.count(old) == 1, (path, old[:60], s.count(old))
        s = s.replace(old, new)
    open(path, "w", encoding="utf-8").write(s)
for f in (D + "index.html", D + "live_web.py"):
    if not os.path.exists(f + ".bak_sk5"): shutil.copy(f, f + ".bak_sk5")
patch(D + "live_web.py", [
 ("def sk_cards():", 'def _skx():\n    try: return json.load(open(os.path.join(os.path.dirname(SKF), "sk_exec_view.json")))\n    except Exception: return {}\ndef sk_cards():'),
 ('out.append({"tf": tf, "n": n,', 'out.append({"br": _skx().get(tf), "tf": tf, "n": n,'),
])
py_compile.compile(D + "live_web.py", doraise=True)
patch(D + "index.html", [
 ("const sc=Object.keys(q.sc||{})", "if(q.br){const B=q.br;card.append(h('div','small',(B.err?'⚠ ':'')+'брокер '+B.acc+': $'+(B.bal==null?'—':B.bal.toFixed(2))+(B.eq!=null?' (equity '+B.eq.toFixed(2)+')':'')+(B.np==null?'':' · заявок '+B.np+' · открыто '+B.no+' · закрыто '+B.nc+' · итог '+(B.pnl>=0?'+':'')+B.pnl.toFixed(2)+' $')))}\n  const sc=Object.keys(q.sc||{})"),
])
s = open(D + "index.html", encoding="utf-8").read(); m = re.findall(r'<script[^>]*>(.*?)</script>', s, re.S); open("/tmp/chk3.js", "w").write(max(m, key=len))
print("node:", subprocess.run(["node", "--check", "/tmp/chk3.js"], capture_output=True, text=True).returncode); print("PATCH5_OK")
