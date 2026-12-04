import os,shutil,subprocess,time,py_compile,sys
L="/opt/trading-bot/positions/shadow_ledger.py"; bk="/opt/trading-bot/bak_sec5mb_"+time.strftime("%Y%m%d_%H%M%S"); os.makedirs(bk); shutil.copy2(L,bk)
s=open(L,encoding="utf-8").read()
old='for r_ in PRE5 if str(r_.get("sym") or "").upper().replace("USDT", "") not in skip_syms]'
new='for r_ in PRE5 if str(r_.get("sym") or "").upper().replace("USDT", "") not in skip_syms and not (r_.get("kind") == "break" and "5m" in brk_tfs)]'
if new in s: print("ALREADY")
elif s.count(old)!=1: print("FAIL",s.count(old)); sys.exit(1)
else: open(L,"w",encoding="utf-8").write(s.replace(old,new)); print("ok")
try: py_compile.compile(L,doraise=True)
except Exception as e: shutil.copy2(bk+"/shadow_ledger.py",L); print("COMPILE FAIL",e); sys.exit(1)
r=subprocess.run("systemctl restart live-web; sleep 6; systemctl is-active live-web",shell=True,capture_output=True,text=True); print("svc",r.stdout.strip())
if r.stdout.strip()!="active": shutil.copy2(bk+"/shadow_ledger.py",L); subprocess.run("systemctl restart live-web",shell=True); print("ROLLED BACK"); sys.exit(1)
code='import sys;sys.path.insert(0,"/opt/trading-bot/positions");import shadow_ledger as S;o=S.compute("/opt/trading-bot/positions_regr")\nfor l in o["lines"]:\n    if l["k"]=="t_5m": print("t_5m closed",l.get("closed"),"wins",l.get("wins"),"open",l.get("open"),"usd",round(l.get("pnl",0),3),"R",l.get("r"))'
r=subprocess.run(["sudo","-u","tbot","/opt/trading-bot/venv/bin/python","-c",code],capture_output=True,text=True); print(r.stdout,r.stderr[-400:]); print("backup",bk)
