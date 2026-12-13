import json
p="/opt/trading-bot/live/data/shadow_bal_trades.json"
d=json.load(open(p))
print(type(d).__name__, list(d.keys())[:10] if isinstance(d,dict) else len(d))
rows=d if isinstance(d,list) else d.get("trades") or d.get("items") or d
if isinstance(rows,dict):
    for k,v in list(rows.items())[:3]: print(k, str(v)[:300])
else:
    print(json.dumps(rows[0],default=str)[:900])
    print(json.dumps(rows[-1],default=str)[:900])
    print(len(rows))
bl=json.load(open("/opt/trading-bot/live/data/bal_lines.json"))
print(type(bl).__name__, list(bl.keys())[:30] if isinstance(bl,dict) else len(bl))
