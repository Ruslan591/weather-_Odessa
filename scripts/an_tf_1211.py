import json,collections,datetime,statistics as st
d=json.load(open('/opt/trading-bot/live/data/shadow_bal_trades.json'))
T0=1795672800000
CUT=int(datetime.datetime(2026,12,4,9,0,tzinfo=datetime.timezone.utc).timestamp()*1000)
A=[v for v in d.values() if v.get('r') is not None and v['t_in']>=T0]
print('total closed since t0',len(A),'keys',sorted(A[0].keys()))
print('last t_in',datetime.datetime.fromtimestamp(max(v['t_in'] for v in A)/1000,datetime.timezone.utc))
print('kinds',collections.Counter(v.get('kind') for v in A))
def agg(X):
    n=len(X)
    if not n: return 'n   0'
    w=sum(1 for x in X if x['r']>0); s=sum(x['r'] for x in X)
    sd=st.pstdev([x['r'] for x in X]) if n>1 else 0
    return 'n %3d win %3.0f%% avgR %+.2f sumR %+7.2f se %.2f'%(n,100.0*w/n,s/n,s,sd/(n**0.5))
order=['5m','15m','30m','1h','2h','4h','6h','12h','1d']
B=[v for v in A if v.get('kind')=='bounce']
print('\n== BOUNCE by tf: all | old(<=04.12 09:00) | new(after) ==')
for tf in order:
    X=[v for v in B if v['tf']==tf]
    if X: print(tf,'ALL',agg(X)); print('   old',agg([v for v in X if v['t_in']<CUT]),'\n   new',agg([v for v in X if v['t_in']>=CUT]))
print('\n== BOUNCE by tf x side (all) ==')
for tf in order:
    for sd in ('long','short'):
        X=[v for v in B if v['tf']==tf and v['side']==sd]
        if X: print(tf,sd,agg(X))
print('\n== BOUNCE by tf x regime (all) ==')
for tf in order:
    for rg in ('up','down','flat'):
        X=[v for v in B if v['tf']==tf and v.get('rg')==rg]
        if X: print(tf,rg,agg(X))
print('\n== other kinds by tf ==')
for k in set(v.get('kind') for v in A)-{'bounce'}:
    for tf in order:
        X=[v for v in A if v.get('kind')==k and v['tf']==tf]
        if X: print(k,tf,agg(X))
print('\n== H1/H2 on NEW 5m bounce (pre-registered) ==')
N5=[v for v in B if v['tf']=='5m' and v['t_in']>=CUT]
print('new 5m',agg(N5))
for sd in ('long','short'): print('H1',sd,agg([v for v in N5 if v['side']==sd]))
def hr(v): return datetime.datetime.fromtimestamp(v['t_in']/1000,datetime.timezone.utc).hour
print('H2 20-24 UTC',agg([v for v in N5 if hr(v)>=20]),'| rest',agg([v for v in N5 if hr(v)<20]))
print('same on OLD 5m: long',agg([v for v in B if v['tf']=='5m' and v['t_in']<CUT and v['side']=='long']),'| short',agg([v for v in B if v['tf']=='5m' and v['t_in']<CUT and v['side']=='short']))
print('\n== H3 mtf: lower tf entered before higher tf, same sym+side, within 4h ==')
tfm={'5m':5,'15m':15,'30m':30,'1h':60,'2h':120,'4h':240,'6h':360}
for v in B: v['S']=str(v['sym']).upper().replace('USDT','')
grp=collections.defaultdict(list)
for a in B:
    if a['tf']!='5m' or a['t_in']<CUT: continue
    rel=None
    for b in B:
        if b is a or b['S']!=a['S'] or b['side']!=a['side'] or tfm[b['tf']]<=5: continue
        dt=b['t_in']-a['t_in']
        if abs(dt)<=240*60000: rel='higher_after' if dt>0 else 'higher_before'
    grp[rel or 'alone'].append(a)
for k,v in grp.items(): print('5m new',k,agg(v))
print('\n== 4h and 6h and 2h: every trade (all kinds) ==')
for tf in ('2h','4h','6h'):
    for v in sorted([x for x in A if x['tf']==tf],key=lambda x:x['t_in']):
        print(tf,datetime.datetime.fromtimestamp(v['t_in']/1000,datetime.timezone.utc).strftime('%d.%m %H:%M'),v['S'] if 'S' in v else str(v['sym']).upper().replace('USDT',''),v['side'],v.get('kind'),v.get('rg'),'r %+.2f'%v['r'],'rp',v.get('rp'),'k',v.get('k'))
print('\n== pair concentration for 1h/4h/6h/30m ==')
for tf in ('30m','1h','4h','6h'):
    sc=collections.defaultdict(list)
    for v in B:
        if v['tf']==tf: sc[str(v['sym'])].append(v['r'])
    print(tf,sorted(((k,len(x),round(sum(x),2)) for k,x in sc.items()),key=lambda z:z[2])[:4],'...',sorted(((k,len(x),round(sum(x),2)) for k,x in sc.items()),key=lambda z:-z[2])[:4])
print('\n== day by day sumR bounce 1h+ ==')
db=collections.defaultdict(float);dn=collections.Counter()
for v in B:
    if tfm.get(v['tf'],0)>=60:
        k=datetime.datetime.fromtimestamp(v['t_in']/1000,datetime.timezone.utc).strftime('%m-%d'); db[k]+=v['r']; dn[k]+=1
for k in sorted(db): print(k,dn[k],'%+.2f'%db[k])
