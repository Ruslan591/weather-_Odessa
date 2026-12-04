import json,collections,datetime
d=json.load(open('/opt/trading-bot/live/data/shadow_bal_trades.json'))
tr=[v for v in d.values() if v.get('r') is not None]
def ts(ms): return datetime.datetime.utcfromtimestamp(ms/1000).strftime('%d.%m %H:%M')
print('total',len(tr),'first',ts(min(t['t_in'] for t in tr)),'last out',ts(max(t['t_out'] for t in tr)))
def agg(L):
    n=len(L); s=sum(t['r'] for t in L); w=sum(1 for t in L if t['r']>0)
    return '%3d  R %+7.2f  win %3.0f%%  avg %+.2f'%(n,s,100.0*w/max(n,1),s/max(n,1))
tfo=['5m','15m','30m','1h','2h','4h','6h','12h','1d']
print('== by tf (all) ==')
for tf in tfo:
    L=[t for t in tr if t['tf']==tf]
    if L: print(tf,agg(L))
print('== by tf, since 24.11 (all)  / k=in only ==')
for tf in tfo:
    L=[t for t in tr if t['tf']==tf and t.get('k')=='in']
    if L: print(tf,'IN',agg(L))
print('== by tf x kind ==')
for tf in tfo:
    for kd in ('bounce','flat','break',None):
        L=[t for t in tr if t['tf']==tf and t.get('kind')==kd]
        if L: print(tf,kd,agg(L))
print('== by tf x side ==')
for tf in ('2h','6h','4h','1h'):
    for sd in ('long','short'):
        L=[t for t in tr if t['tf']==tf and t['side']==sd]
        if L: print(tf,sd,agg(L))
print('== by tf x regime ==')
for tf in ('2h','6h','4h','1h'):
    for rg in ('up','down','flat'):
        L=[t for t in tr if t['tf']==tf and t.get('rg')==rg]
        if L: print(tf,rg,agg(L))
for tf in ('2h','6h'):
    print('== trades',tf,'==')
    for t in sorted([t for t in tr if t['tf']==tf],key=lambda x:x['t_in']):
        print(t['sn'],ts(t['t_in']),ts(t['t_out']),t['sym'],t['side'][0],t.get('kind'),t.get('rg'),t.get('k'),'r%+.2f'%t['r'],'net%+.2f'%t['net_pct'],'rp%.2f'%(t.get('rp') or 0))
