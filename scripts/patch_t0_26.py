import os,shutil,subprocess,time,py_compile,sys,json
L="/opt/trading-bot/positions/shadow_ledger.py"; H="/opt/trading-bot/live/index.html"; B="/opt/trading-bot/positions_regr/shadow_bal.json"
bk="/opt/trading-bot/bak_t0_"+time.strftime("%Y%m%d_%H%M%S"); os.makedirs(bk)
for f in (L,H,B): shutil.copy2(f,bk)
T0=1795672800000   # 2026-11-26 06:00:00 UTC
s=open(L,encoding="utf-8").read()
old='PRE5 = [r for r in allr.values() if r.get("tf") == "5m"]'
new='for key in list(allr):                           # старт баланса t0: более ранние сделки журнала не считаются (остаются в файле)\n        if (allr[key].get("t_in") or 0) < t0: allr.pop(key)\n    PRE5 = [r for r in allr.values() if r.get("tf") == "5m"]'
if "более ранние сделки журнала не считаются" in s: print("ALREADY ledger")
elif s.count(old)!=1: print("FAIL ledger",s.count(old)); sys.exit(1)
else: open(L,"w",encoding="utf-8").write(s.replace(old,new)); print("ok ledger")
h=open(H,encoding="utf-8").read()
oh='; у части сделок до 26.11 тип сигнала неизвестен, там пробойное правило не применяется'
if oh in h and h.count(oh)==1: open(H,"w",encoding="utf-8").write(h.replace(oh,'')); print("ok html")
else: print("html phrase skipped",h.count(oh))
c=json.load(open(B,encoding="utf-8")); print("t0 before",c.get("t0")); c["t0"]=T0
with open(B,"w",encoding="utf-8") as f: json.dump(c,f,ensure_ascii=False,indent=1)
print("t0 after",json.load(open(B,encoding="utf-8"))["t0"])
try: py_compile.compile(L,doraise=True)
except Exception as e:
    print("COMPILE FAIL",e)
    for f,n in ((L,"shadow_ledger.py"),(H,"index.html"),(B,"shadow_bal.json")): shutil.copy2(bk+"/"+n,f)
    sys.exit(1)
r=subprocess.run("systemctl restart live-web; sleep 6; systemctl is-active live-web",shell=True,capture_output=True,text=True); print("svc",r.stdout.strip())
if r.stdout.strip()!="active":
    for f,n in ((L,"shadow_ledger.py"),(H,"index.html"),(B,"shadow_bal.json")): shutil.copy2(bk+"/"+n,f)
    subprocess.run("systemctl restart live-web",shell=True); print("ROLLED BACK"); sys.exit(1)
code='import sys;sys.path.insert(0,"/opt/trading-bot/positions");import shadow_ledger as S;o=S.compute("/opt/trading-bot/positions_regr")\nprint("t0",o["t0"],"start",o["start"])\nfor l in o["lines"]: print(l["k"],"closed",l.get("closed"),"wins",l.get("wins"),"open",l.get("open"),"usd",round(l.get("pnl",0),3),"R",l.get("r"))'
r=subprocess.run(["sudo","-u","tbot","/opt/trading-bot/venv/bin/python","-c",code],capture_output=True,text=True); print(r.stdout[-2500:],r.stderr[-400:]); print("backup",bk)
