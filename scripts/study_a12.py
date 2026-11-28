import subprocess,shutil,time,py_compile,json,sys
p="/opt/tg-notify/tg_shadow.py"; ts=time.strftime("%Y%m%d_%H%M%S"); bak=p+".bak_flatbrk_"+ts; shutil.copy2(p,bak)
s=open(p,encoding="utf-8").read()
a='        if c.get("score_filter", False):\n            try:\n                st = json.load(open(os.path.join(D, "tg_regime.json")'
assert s.count(a)==1
new='''        tf_ = it.get("tf") or "5m"; rg_ = (it.get("rg") or {}).get("regime")
        if rg_ == "flat" and tf_ in (c.get("block_flat_tfs") or []):      # 28.11: flat на 15m/1h даёт минус (журнал с 24.11: 1h -5.9 R, 15m -2.0 R), 4h не трогаем
            return "фильтр режима: flat на %s не берём" % tf_
        if it.get("kind") == "break" and tf_ in (c.get("block_break_tfs") or []):      # 28.11: пробой на 15m/4h даёт минус (15m -4.9 R, 4h -4.6 R)
            return "фильтр пробоя: пробой на %s не берём" % tf_
'''
s=s.replace(a,new+a); open(p,"w",encoding="utf-8").write(s)
try: py_compile.compile(p,doraise=True)
except Exception as e: shutil.copy2(bak,p); print("COMPILE FAIL",e); sys.exit(1)
cf="/opt/trading-bot/positions_regr/shadow_cfg.json"; shutil.copy2(cf,cf+".bak_"+ts)
c=json.load(open(cf)); c["block_flat_tfs"]=["15m","1h"]; c["block_break_tfs"]=["15m","4h"]; json.dump(c,open(cf,"w"))
subprocess.run("systemctl restart tg-bot-regr",shell=True); time.sleep(8)
print(subprocess.run("systemctl is-active tg-bot-regr tg-shadow-scan; tail -n 5 /opt/trading-bot/positions_regr/tg.log 2>/dev/null",shell=True,capture_output=True,text=True).stdout.encode("ascii","replace").decode())
print("bak",bak)
