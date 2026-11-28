import json
L=open("/opt/tg-notify/tg_shadow_scan.py",encoding="utf-8").read().split("\n")
for i,l in enumerate(L):
    if "tfs" in l or "def " in l or "TF" in l: print(i+1,l[:200].encode("ascii","replace").decode())
its={str(i["id"]):i for i in json.load(open("/opt/trading-bot/positions_regr/shadow.json"))["items"]}
for k in ("735","737","742"):
    i=its[k]; print(k,json.dumps({a:i.get(a) for a in ("tf","wid","w","setup","kind","mid")},ensure_ascii=True)[:500])
