import json, urllib.request, statistics as S, collections
P="/opt/trading-bot/positions_regr/"
def get(u):
    return json.load(urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":"x"}),timeout=40))
tick={}; src="none"
for u,nm in (("https://fapi.binance.com/fapi/v1/exchangeInfo","futures"),("https://data-api.binance.vision/api/v3/exchangeInfo","spot")):
    try:
        for s in get(u)["symbols"]:
            for f in s["filters"]:
                if f["filterType"]=="PRICE_FILTER": tick.setdefault(s["symbol"],float(f["tickSize"]))
        src=nm if src=="none" else src+"+"+nm
        if nm=="futures": break
    except Exception as e: print("tick src fail",nm,str(e)[:60])
print("tick source",src,"symbols",len(tick))
b=json.load(open("/opt/trading-bot/live/data/bal_lines.json")); l4=set(str(i) for i in b["lines"]["l2"]["ids"])
items=json.load(open(P+"shadow.json"))["items"]
def rec(x):
    st=x.get("status"); s=(x.get("p") if st in ("closed","open") else x.get("cf")) or {}
    if not s.get("t_out") or s.get("net_pct") is None or not s.get("tp"): return None
    return s
def analyse(rows,name):
    print("\n=== %s: n=%d"%(name,len(rows)))
    R=[]
    for x,s in rows:
        sd=1 if s["side"]=="long" else -1; e=s["entry"]; tp=s["tp"]; tk=tick.get(s["sym"])
        if not tk: continue
        ext=s.get("hi") if sd==1 else s.get("lo")
        if ext is None: ext=e*(1+sd*(s.get("mfe_pct") or 0)/100)
        hit=s.get("reason")=="target"
        dtp=(tp-ext)*sd/tk                    # ticks left to tp at best price (<=0 means reached)
        be=s.get("be_px"); dbe=(be-ext)*sd/tk if be else None
        armed=bool(s.get("armed") or s.get("armed_t") or s.get("be2_done") or s.get("trail_t") or s.get("reason")=="trail/BE" or (dbe is not None and dbe<=0))
        tpd=abs(tp/e-1)*100; tkp=tk/e*100
        R.append(dict(x=x,s=s,sd=sd,e=e,tp=tp,tk=tk,ext=ext,hit=hit,dtp=dtp,dbe=dbe,armed=armed,tpd=tpd,tkp=tkp,net=s["net_pct"],reason=s.get("reason"),tf=s.get("tf")))
    n=len(R); h=sum(r["hit"] for r in R)
    print("trades",n,"target hit",h,"(%.0f%%)"%(100*h/max(n,1)),"| armed(BE reached)",sum(r["armed"] for r in R))
    print("median tick as %% of price",round(S.median(r["tkp"] for r in R),4),"| median tp distance %%",round(S.median(r["tpd"] for r in R),3),"| median tp distance in ticks",round(S.median(r["tpd"]/r["tkp"] for r in R)))
    edges=[0,5,10,20,30,50,100,200,10**9]
    def hist(vals,label):
        c=collections.Counter()
        for v in vals:
            for a,bb in zip(edges,edges[1:]):
                if a<v<=bb: c[(a,bb)]+=1; break
        print(label,"n=%d:"%len(vals)," ".join("%d-%s:%d"%(a,"inf" if bb>10**8 else bb,c[(a,bb)]) for a,bb in zip(edges,edges[1:])))
    miss=[r for r in R if not r["hit"]]
    hist([r["dtp"] for r in miss if r["dtp"]>0],"TP: ticks short of target among non-hit")
    nb=[r for r in R if not r["armed"] and r["dbe"] is not None]
    hist([r["dbe"] for r in nb if r["dbe"]>0],"BE: ticks short of BE trigger among not-armed")
    # also in percent of tp distance
    def hp(vals,label):
        ed=[0,2,5,10,20,40,70,100.001]; c=collections.Counter()
        for v in vals:
            for a,bb in zip(ed,ed[1:]):
                if a<=v<bb: c[(a,bb)]+=1; break
        print(label,"n=%d:"%len(vals)," ".join("%g-%g%%:%d"%(a,bb,c[(a,bb)]) for a,bb in zip(ed,ed[1:])))
    hp([100*(r["dtp"]*r["tkp"])/r["tpd"] for r in miss if r["dtp"]>0],"TP: shortfall as % of full tp distance")
    for k in (5,10,20,30,50):
        nm=[r for r in miss if 0<r["dtp"]<=k]
        # effect of moving tp k ticks closer: hit trades lose k ticks; near-misses become tp wins
        d_loss=sum(-k*r["tkp"] for r in R if r["hit"])
        d_gain=0
        for r in nm:
            s=r["s"]; newnet=(r["tpd"]-k*r["tkp"])-(s.get("fee_in",0.02)+s.get("fee_tp",0.02)); d_gain+=newnet-r["net"]
        print("tp -%2d ticks: near-miss trades %2d (%.0f%% of non-hit) | extra %%-pnl: gain %+.2f, cost on %d hits %+.2f, total %+.2f%% (sum of trade %%; dataset net now %+.2f%%)"%(k,len(nm),100*len(nm)/max(len(miss),1),d_gain,h,d_loss,d_gain+d_loss,sum(r["net"] for r in R)))
    # BE moved closer: only not-armed trades closed by stop; new exit at lock_px
    for k in (5,10,20,30,50):
        nm=[r for r in nb if 0<r["dbe"]<=k and r["reason"]=="stop"]
        gain=0
        for r in nm:
            s=r["s"]; lk=s.get("lock_px")
            if not lk: continue
            lg=(lk/r["e"]-1)*100*r["sd"]-(s.get("fee_in",0.02)+0.05); gain+=lg-r["net"]
        print("BE -%2d ticks: stop-outs that would have armed BE %2d of %d not-armed stops | gain %+.2f%% (exit at lock_px, taker 0.05); cost: none on trades already armed"%(k,len(nm),sum(1 for r in nb if r["reason"]=="stop"),gain))
    # list the closest misses
    cl=sorted([r for r in miss if r["dtp"]>0],key=lambda r:r["dtp"])[:8]
    print("closest TP misses:"," | ".join("%s %s %s %dt (%.0f%% of dist) %s"%(r["s"]["sym"].replace("USDT",""),r["tf"],r["reason"],r["dtp"],100*r["dtp"]*r["tkp"]/r["tpd"],"") for r in cl))
all_rows=[(x,rec(x)) for x in items if x.get("var")=="A"]; all_rows=[(x,s) for x,s in all_rows if s]
analyse([(x,s) for x,s in all_rows if str(x.get("id")) in l4],"line 4 balance (l2 ids)")
analyse(all_rows,"ALL shadow trades var A (any line, with closed result)")
