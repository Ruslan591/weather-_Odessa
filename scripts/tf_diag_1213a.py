import json
d=json.load(open("/opt/trading-bot/positions_regr/shadow.json"))
its=d["items"] if isinstance(d,dict) else d
print("n",len(its), "topkeys", list(d.keys()) if isinstance(d,dict) else "")
from collections import Counter
print(Counter((i.get("tf"),i.get("status")) for i in its))
c=[i for i in its if i.get("status")=="closed"]
print(json.dumps(c[-1],default=str)[:1800])
