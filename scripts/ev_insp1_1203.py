import json,glob,os,time,collections
for d in ["regr","afd","combo",""]:
    p="/opt/trading-bot/positions%s/positions.json"%(("_"+d) if d else "")
    try:
        j=json.load(open(p))
    except Exception as e:
        print(p,"ERR",e); continue
    items=j if isinstance(j,list) else j.get("positions",j)
    if isinstance(items,dict): items=list(items.values())
    print("==",p,"n=",len(items),"mtime",time.strftime("%Y-%m-%d %H:%M",time.gmtime(os.path.getmtime(p))))
    if items:
        print("keys",sorted(items[-1].keys()))
        last=items[-1]
        print({k:(str(v)[:60]) for k,v in last.items() if k not in("sw_hist","ext_hist","log","hist")})
