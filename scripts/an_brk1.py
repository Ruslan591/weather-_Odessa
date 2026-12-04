import json
d=json.load(open('/opt/trading-bot/live/data/shadow_bal_trades.json'))
tr=[v for v in d.values() if v.get('r') is not None and v.get('kind')=='break']
def agg(L):
    n=len(L); s=sum(t['r'] for t in L); w=sum(1 for t in L if t['r']>0)
    return '%3d  R %+7.2f  win %3.0f%%'%(n,s,100.0*w/max(n,1))
print('BREAK trades (kind known):',len(tr))
for tf in ['5m','15m','30m','1h','2h','4h','6h','1d']:
    for rg in ('flat','up','down'):
        L=[t for t in tr if t['tf']==tf and t.get('rg')==rg]
        if L: print(tf,rg,agg(L))
    L=[t for t in tr if t['tf']==tf]
    if L: print(tf,'ALL',agg(L))
print('all tf flat',agg([t for t in tr if t.get('rg')=='flat']))
print('all tf up/down',agg([t for t in tr if t.get('rg') in('up','down')]))
print('1h-6h flat',agg([t for t in tr if t.get('rg')=='flat' and t['tf'] in('1h','2h','4h','6h')]))
