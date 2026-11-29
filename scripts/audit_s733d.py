import json, time, urllib.request
SYM='HAEDALUSDT'; ENTRY=0.019695907; STOP=0.020734524908758923; T_OUT=1795914060000; T_IN=1795870904121
B='https://data-api.binance.vision/api/v3/aggTrades?symbol=%s&startTime=%d&endTime=%d&limit=1000'
def trades(a,b):
    out=[]; cur=a
    while cur<b:
        u=B%(SYM,cur,min(b,cur+3600000-1))
        r=json.load(urllib.request.urlopen(u,timeout=25))
        if not r: break
        out+=r
        last=r[-1]['T']
        if len(r)<1000: break
        cur=last+1
        if len(out)>60000: break
    return out
ms=lambda t: time.strftime('%H:%M:%S',time.gmtime(t/1000))+'.%03d'%(t%1000)
def secbars(tr, a, b):
    bars={}
    for x in tr:
        s=x['T']//1000
        if a<=x['T']<b:
            p=float(x['p']); q=float(x['q'])
            c=bars.setdefault(s,[p,p,p,p,0.0,0]); c[1]=max(c[1],p); c[2]=min(c[2],p); c[3]=p; c[4]+=q*p; c[5]+=1
    for s in sorted(bars):
        o,h,l,c,v,n=bars[s]; print(time.strftime('%H:%M:%S',time.gmtime(s)),'o %.6f h %.6f l %.6f c %.6f usd %.0f n %d'%(o,h,l,c,v,n))
print('=== EXIT: window 00:59:30..01:01:30 UTC (t_out minute 01:00-01:01)')
tr=trades(T_OUT-150000, T_OUT+90000)
print('trades',len(tr))
pk=max(tr,key=lambda x:float(x['p'])); print('peak',pk['p'],ms(pk['T']))
trig=[x for x in tr if float(x['p'])<=STOP and x['T']>=pk['T']]
if trig:
    t0=trig[0]['T']; print('first trade <= stop (%.7f):'%STOP, trig[0]['p'], ms(t0), 'seconds after peak %.2f'%((t0-pk['T'])/1000.0))
    for lat in (0,100,300,500,1000,2000,5000):
        nxt=[x for x in tr if x['T']>=t0+lat]
        if nxt:
            f=float(nxt[0]['p']); g=(f/ENTRY-1)*100; print('latency %5d ms -> fill %.7f gross %.2f%% net %.2f%% (paper gross 5.25%% net 5.18%%)'%(lat,f,g,g-0.07))
    after=[float(x['p']) for x in tr if t0<=x['T']<=t0+60000]
    print('min price within 60s after trigger',min(after))
else: print('no trade <= stop after peak')
print('--- seconds from peak-20s to peak+80s')
secbars(tr, pk['T']-20000, pk['T']+80000)
print('=== ENTRY: window around t_in 13:01:44 UTC')
tr2=trades(T_IN-120000, T_IN+180000)
print('trades',len(tr2))
at=[x for x in tr2 if x['T']>=T_IN]
print('first trade at/after t_in',at[0]['p'],ms(at[0]['T']))
hit=[x for x in tr2 if float(x['p'])<=ENTRY and x['T']>=T_IN]
print('first trade <= entry limit after t_in:', (hit[0]['p'],ms(hit[0]['T'])) if hit else None)
print('min price in window after t_in', min(float(x['p']) for x in at))
secbars(tr2, T_IN-10000, T_IN+60000)
