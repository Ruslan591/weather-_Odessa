import json,time,collections
P="/opt/trading-bot/positions_regr/"
f=lambda ms:time.strftime("%d %H:%M",time.gmtime(ms/1000)) if ms else "-"
its=json.load(open(P+"shadow.json"))["items"]
t0=time.mktime((2026,11,28,8,0,0,0,0,0))-time.timezone
rec=[i for i in its if (i.get("t_sig") or i.get("t_in") or 0)/1000>=t0 and i.get("var")!="B"]
print("since 28.11 08:00 UTC:",len(rec),collections.Counter((i.get("tf"),i.get("status")) for i in rec))
for i in rec:
    if i.get("tf")=="5m": print({k:(str(i.get(k))[:60]) for k in ("id","sym","status","why","t_sig","t_in","src","chan","origin","wid","scan")}, f(i.get("t_sig") or i.get("t_in")))
print(sorted(set(i.keys()) for i in rec[:1])[0] if rec else "")
print(open(P+"shadow_cfg.json").read()[:900])
