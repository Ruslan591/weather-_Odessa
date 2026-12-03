import json,time,collections
p="/opt/trading-bot/live/data/shadow_bal_trades.json"
j=json.load(open(p))
print(type(j).__name__, list(j.keys())[:10] if isinstance(j,dict) else len(j))
items=j if isinstance(j,list) else None
if items is None:
    for k,v in j.items():
        print(k,type(v).__name__, (len(v) if hasattr(v,"__len__") else v))
        if isinstance(v,list) and v and isinstance(v[0],dict): items=v; print("using",k)
print(len(items)); 
print({k:str(v)[:60] for k,v in items[-1].items()})
print({k:str(v)[:60] for k,v in items[0].items()})
