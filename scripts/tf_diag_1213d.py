import json
from collections import Counter
s=json.load(open("/opt/trading-bot/positions_regr/shadow.json"))["items"]
for tf in ["4h","6h"]:
    its=[i for i in s if i.get("tf")==tf]
    print(tf,len(its))
    c=Counter(); k=Counter()
    for i in its:
        k[(i.get("kind"),i.get("side"))]+=1
        for key in ("why","why_st","reason","fl","verdict"):
            if i.get(key): c[str(i[key])[:60]]+=1
    print(" kinds",k.most_common(6)); print(" reasons",c.most_common(8))
    print(" keys",sorted(its[0].keys()) if its else "")
    print(json.dumps({x:its[0].get(x) for x in ("why","verdict","cf","rows")},default=str)[:700] if its else "")
ev=json.load(open("/opt/trading-bot/positions_regr/chan_missed.json"))
print(type(ev).__name__, len(ev))
m=ev if isinstance(ev,list) else list(ev.values())
c=Counter()
for x in m:
    if isinstance(x,dict) and x.get("tf") in ("4h","6h"): c[(x["tf"],str(x.get("why"))[:50])]+=1
print(c.most_common(12))
