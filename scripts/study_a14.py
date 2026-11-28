import json
P="/opt/trading-bot/positions_regr/"
print(open(P+"shadow_bal.json").read()[:500])
tr=json.load(open("/opt/trading-bot/live/data/shadow_bal_trades.json"))
print(list(tr.keys())[:3], len(tr))
nok=[k for k,r in tr.items() if "kind" not in r]
kinds={}
for f in ("shadow_paths.jsonl","shadow_in.jsonl"):
    n=0
    for l in open(P+f):
        try: d=json.loads(l)
        except Exception: continue
        if d.get("id") is not None and d.get("kind"): kinds[str(d["id"])]=d["kind"]; n+=1
    print(f,n)
cur={str(i["id"]):i.get("kind") for i in json.load(open(P+"shadow.json"))["items"]}
miss=[k for k,r in tr.items() if str(r["id"]) not in kinds and str(r["id"]) not in cur]
print("records",len(tr),"without kind in rec",sum(1 for r in tr.values() if not r.get("kind")),"not recoverable",len(miss))
