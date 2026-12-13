import json, statistics as st
from collections import Counter
d=json.load(open("/opt/trading-bot/live/data/shadow_bal_trades.json"))
rows=list(d.values())
print("trades",len(rows), Counter(r["k"] for r in rows))
TFH={"1m":1/60,"5m":5/60,"15m":.25,"30m":.5,"1h":1,"2h":2,"4h":4,"6h":6,"1d":24}
print("tf n  med_h  mean_h  max_h  med_in_candles  netR_sum  mean_net%")
for tf in ["5m","15m","30m","1h","2h","4h","6h","1d"]:
    r=[x for x in rows if x["tf"]==tf and x.get("t_out")]
    if not r: print(tf,0); continue
    h=[(x["t_out"]-x["t_in"])/3.6e6 for x in r]
    print(tf,len(r),round(st.median(h),1),round(st.mean(h),1),round(max(h),1),round(st.median(h)/TFH[tf],1),round(sum(x["r"] for x in r),2),round(st.mean(x["net_pct"] for x in r),2))
print()
for tf in ["4h","6h"]:
    for x in sorted([x for x in rows if x["tf"]==tf], key=lambda x:x["t_in"]):
        import datetime
        f=lambda t: datetime.datetime.utcfromtimestamp(t/1000).strftime("%m-%d %H:%M")
        print(tf,x["sym"],x["side"],x["k"],f(x["t_in"]),f(x["t_out"]),round((x["t_out"]-x["t_in"])/3.6e6,1),"h r",x["r"],"net",x["net_pct"])
s=json.load(open("/opt/trading-bot/positions_regr/shadow.json"))["items"]
print()
for tf in ["4h","6h"]:
    its=[i for i in s if i.get("tf")==tf]
    print(tf,"in shadow.json",len(its),Counter(i["status"] for i in its))
    c=Counter()
    for i in its:
        if i["status"]=="filtered":
            bad=[r[1] for r in i.get("rows",[]) if r and r[0] is False]
            c[",".join(bad[:2]) or "?"]+=1
    print(" filtered reasons",c.most_common(8))
cfg=json.load(open("/opt/trading-bot/positions_regr/shadow_cfg.json")); print(cfg)
