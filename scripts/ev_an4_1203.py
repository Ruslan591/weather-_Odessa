import json
j=json.load(open("/opt/trading-bot/live/data/shadow_bal_trades.json"))
ks=list(j.keys())
for k in (ks[-1],[x for x in ks if x.endswith("in")][-1]):
    print(k,{a:str(b)[:70] for a,b in j[k].items()})
