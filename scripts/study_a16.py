import json,time
P="/opt/trading-bot/positions_regr/"
tr=json.load(open("/opt/trading-bot/live/data/shadow_bal_trades.json"))
its={str(i["id"]):i for i in json.load(open(P+"shadow.json"))["items"]}
kn={}
for l in open(P+"shadow_paths.jsonl"):
    try: d=json.loads(l); kn[str(d["id"])]=d["kind"]
    except Exception: pass
for k,i in its.items():
    if i.get("kind"): kn[k]=i["kind"]
scan=[]
for l in open(P+"shadow_in.jsonl"):
    try: d=json.loads(l)
    except Exception: continue
    w=d.get("w") or {}; scan.append((d["t"],w.get("sym"),w.get("side"),d.get("tf") or w.get("tf"),w.get("line")))
print("scan",len(scan),scan[0])
def derive(r):
    best=None
    for t,sym,side,tf,line in scan:
        if sym==r["sym"] and side==r["side"] and tf==r["tf"] and -600000<=r["t_in"]-t<=3600000:
            if best is None or abs(r["t_in"]-t)<abs(r["t_in"]-best[0]): best=(t,line)
    if not best or not best[1]: return None
    up=best[1]=="upper"; lg=r["side"]=="long"
    return "break" if (up==lg) else "bounce"
ok=bad=none=0
for k,r in tr.items():
    if r["id"] in kn:
        d=derive(r)
        if d is None: none+=1
        elif d==kn[r["id"]]: ok+=1
        else: bad+=1
print("validation known: match",ok,"mismatch",bad,"nomatch",none)
un=[r for r in tr.values() if r["id"] not in kn]
dd=[derive(r) for r in un]; print("unknown",len(un),"derived",sum(x is not None for x in dd),{x:dd.count(x) for x in set(dd)})
