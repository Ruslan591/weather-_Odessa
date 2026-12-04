import json,os,shutil,time,subprocess,datetime
P="/opt/trading-bot/positions_regr/shadow_cfg.json"
bk=P+".bak_nobrk_"+time.strftime("%Y%m%d_%H%M%S"); shutil.copy2(P,bk)
c=json.load(open(P,encoding="utf-8"))
print("before",c.get("block_break_tfs"))
c["block_break_tfs"]=["5m","15m","30m","1h","2h","4h","6h","12h","1d"]
with open(P,"w",encoding="utf-8") as f: json.dump(c,f,ensure_ascii=False,indent=1)   # на месте: владелец файла (tbot) не меняется
print("after",json.load(open(P,encoding="utf-8")).get("block_break_tfs"),"backup",bk)
print(subprocess.run(["ls","-l",P],capture_output=True,text=True).stdout.strip())
d=json.load(open("/opt/trading-bot/live/data/shadow_bal_trades.json"))
first={}
for v in d.values():
    tf=v["tf"]; first[tf]=min(first.get(tf,9e18),v["t_in"])
for tf,t in sorted(first.items()): print("first",tf,datetime.datetime.fromtimestamp(t/1000,datetime.timezone.utc).strftime("%d.%m %H:%M UTC"))
code='import sys;sys.path.insert(0,"/opt/trading-bot/positions");import shadow_ledger as S;o=S.compute("/opt/trading-bot/positions_regr")\nprint("t0",o["t0"],"start",o["start"],"skip_break_tfs",o["skip_break_tfs"])\nfor l in o["lines"]: print(l["k"],"closed",l.get("closed"),"wins",l.get("wins"),"open",l.get("open"),"usd",round(l.get("pnl",0),3),"R",l.get("r"))'
r=subprocess.run(["sudo","-u","tbot","/opt/trading-bot/venv/bin/python","-c",code],capture_output=True,text=True); print(r.stdout[-2500:],r.stderr[-500:])
