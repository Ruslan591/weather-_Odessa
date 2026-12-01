import json
P="/opt/trading-bot/positions_regr/"
b=json.load(open("/opt/trading-bot/live/data/bal_lines.json"))
print("top keys",list(b.keys())); l=b["lines"]; print("lines",list(l.keys()))
for k,v in l.items(): print(k,{a:(v[a] if not isinstance(v[a],(list,dict)) else type(v[a]).__name__+str(len(v[a]))) for a in v})
tl=l["l2"]["tl"]; print("tl sample",tl[:2]); print("tl len",len(tl))
it=json.load(open(P+"shadow.json"))["items"]; print("items",len(it))
x=[i for i in it if i.get("p") and i.get("status")=="closed"][0]
print("item keys",list(x.keys())); print("p keys",{k:x["p"][k] for k in x["p"] if k not in ("tl","ev")})
