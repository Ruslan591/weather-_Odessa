import json,datetime,collections
d=json.load(open('/opt/trading-bot/live/data/shadow_bal_trades.json'))
t0=1795672800000
L=[v for v in d.values() if v.get('r') is not None and v.get('kind')=='bounce' and v['tf']=='5m' and v['t_in']>=t0]
print('n',len(L),'keys',sorted(L[0].keys()))
def agg(X):
    n=len(X)
    if not n: return 'n   0'
    w=sum(1 for x in X if x['r']>0); s=sum(x['r'] for x in X)
    return 'n %3d win %3.0f%% avgR %+.2f sumR %+7.2f'%(n,100.0*w/n,s/n,s)
print('ALL',agg(L))
print('== side x regime ==')
for sd in ('long','short'):
    for rg in ('up','down','flat'):
        print(sd,rg,agg([x for x in L if x['side']==sd and x.get('rg')==rg]))
print('== side =='); [print(sd,agg([x for x in L if x['side']==sd])) for sd in ('long','short')]
print('== with-trend vs counter ==')
wt=[x for x in L if (x['side']=='long' and x.get('rg')=='up') or (x['side']=='short' and x.get('rg')=='down')]
ct=[x for x in L if (x['side']=='long' and x.get('rg')=='down') or (x['side']=='short' and x.get('rg')=='up')]
print('with-trend',agg(wt)); print('counter-trend',agg(ct)); print('flat',agg([x for x in L if x.get('rg')=='flat']))
print('== hour UTC (4h blocks) ==')
hb=collections.defaultdict(list)
for x in L: hb[datetime.datetime.fromtimestamp(x['t_in']/1000,datetime.timezone.utc).hour//4*4].append(x)
for h in sorted(hb): print('%02d-%02d'%(h,h+4),agg(hb[h]))
print('== day ==')
db=collections.defaultdict(list)
for x in L: db[datetime.datetime.fromtimestamp(x['t_in']/1000,datetime.timezone.utc).strftime('%d.%m')].append(x)
for k in sorted(db,key=lambda s:(s[3:],s[:2])): print(k,agg(db[k]))
print('== k in/cf =='); [print(k,agg([x for x in L if x.get('k')==k])) for k in ('in','cf')]
print('== top syms by count ==')
sc=collections.defaultdict(list)
for x in L: sc[x['sym']].append(x)
for s,X in sorted(sc.items(),key=lambda kv:-len(kv[1]))[:8]: print(s,agg(X))
for key in ('sc','score','cf_reason','why','fr'):
    if key in L[0]: print('has key',key,L[0][key])
