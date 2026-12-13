import json
from collections import defaultdict
d=json.load(open("/opt/trading-bot/live/data/shadow_bal_trades.json"))
s=json.load(open("/opt/trading-bot/positions_regr/shadow.json"))["items"]
byid={str(i["id"]):i for i in s}
bl=json.load(open("/opt/trading-bot/live/data/bal_lines.json"))
print("lines keys sample", [ (k, str(v)[:150]) for k,v in list(bl["lines"].items())[:0]] if isinstance(bl["lines"],dict) else str(bl["lines"][0])[:400])
def cls(w):
    w=w or ""
    if "\u043f\u0440\u043e\u0431" in w: return "break"
    if "\u0441\u0442\u043e\u0440\u043e\u043d" in w: return "side_regime"
    if "BTC" in w: return "btc_rsi"
    return "other:"+w[:40]
res=defaultdict(list)
for k,t in d.items():
    if t["tf"] not in ("4h","6h"): continue
    it=byid.get(t["id"])
    why=cls(it.get("why")) if it else ("taken/none:"+t["k"])
    res[(t["tf"],why)].append(t)
for key,v in sorted(res.items()):
    print(key,len(v),"sumR",round(sum(x["r"] for x in v),2),"wins",sum(1 for x in v if x["r"]>0),"avgR",round(sum(x["r"] for x in v)/len(v),2), "regime",{r:sum(1 for x in v if x.get("rg")==r) for r in set(x.get("rg") for x in v)})
# filtered items without trades (cf not run / still open)
for tf in ("4h","6h"):
    its=[i for i in s if i["tf"]==tf]
    nt=sum(1 for i in its if str(i["id"])+"cf" in d)
    print(tf,"filtered items",len(its),"with cf trade",nt)
