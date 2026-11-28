import json,os,time
P="/opt/trading-bot/positions_regr/"
L=open(P+"shadow_in.jsonl").read().splitlines(); print(len(L)); print(L[0][:500]); print(L[len(L)//2][:500])
tr=json.load(open("/opt/trading-bot/live/data/shadow_bal_trades.json"))
f=lambda ms:time.strftime("%d %H:%M",time.gmtime(ms/1000))
cur={str(i["id"]) for i in json.load(open(P+"shadow.json"))["items"]}
pa=set()
for l in open(P+"shadow_paths.jsonl"):
    try: pa.add(str(json.loads(l)["id"]))
    except Exception: pass
m=sorted((r["t_in"],r["id"],r["sym"],r["tf"]) for r in tr.values() if r["id"] not in cur and r["id"] not in pa)
print(len(m),f(m[0][0]),f(m[-1][0]))
print([x for x in os.listdir(P) if "bak" in x or "shadow" in x])
