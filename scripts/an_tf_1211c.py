import json,datetime,collections
f=lambda t:datetime.datetime.fromtimestamp(t/1000,datetime.timezone.utc).strftime('%d.%m %H:%M')
S=json.load(open('/opt/trading-bot/positions_regr/shadow.json'))
it=S['items']
print('shadow items',len(it),'keys',sorted(it[0].keys())[:30])
c=collections.Counter()
last={}
for x in it:
    tf=x.get('tf'); c[(tf,x.get('status'))]+=1
    t=x.get('t') or x.get('t_sig') or x.get('ts') or 0
    if tf not in last or t>last[tf]: last[tf]=t
print({k:v for k,v in c.items() if k[0] in ('15m','30m','1h')})
print('last signal per tf',{k:(f(v) if v>1e11 else v) for k,v in last.items()})
w=[x for x in it if x.get('tf')=='15m']
w.sort(key=lambda x:x.get('t') or x.get('t_sig') or 0)
for x in w[-6:]: print({k:x.get(k) for k in ('sn','sym','side','kind','status','why','rg','t','t_sig')})
d=json.load(open('/opt/trading-bot/live/data/shadow_bal_trades.json'))
T0=1795672800000
B=[v for v in d.values() if v.get('r') is not None and v['t_in']>=T0 and v.get('kind')=='bounce']
def agg(X):
    n=len(X)
    if not n: return 'n 0'
    w=sum(1 for x in X if x['r']>0); s=sum(x['r'] for x in X)
    return 'n %3d win %3.0f%% avgR %+.2f sumR %+.2f'%(n,100.0*w/n,s/n,s)
print('RAW journal, bounce, by tf: with-trend / counter / flat')
for tf in ('5m','15m','30m','1h','4h'):
    X=[v for v in B if v['tf']==tf]
    wt=[v for v in X if (v['side']=='long' and v.get('rg')=='up') or (v['side']=='short' and v.get('rg')=='down')]
    ct=[v for v in X if (v['side']=='long' and v.get('rg')=='down') or (v['side']=='short' and v.get('rg')=='up')]
    fl=[v for v in X if v.get('rg')=='flat']
    print(tf,'WITH',agg(wt),'| COUNTER',agg(ct),'| FLAT',agg(fl))
print('ALL tf: WITH',agg([v for v in B if (v['side']=='long' and v.get('rg')=='up') or (v['side']=='short' and v.get('rg')=='down')]),'| COUNTER',agg([v for v in B if (v['side']=='long' and v.get('rg')=='down') or (v['side']=='short' and v.get('rg')=='up')]))
for k in ('in','cf'): print('k',k,agg([v for v in B if v.get('k')==k]))
