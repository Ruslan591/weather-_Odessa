import json,collections,statistics as st
d=json.load(open('/opt/trading-bot/live/data/shadow_bal_trades.json'))
t0=1795672800000
L=[v for v in d.values() if v.get('r') is not None and v.get('kind')=='bounce' and v['t_in']>=t0]
for v in L: v['S']=str(v['sym']).upper().replace('USDT','')
tfm={'5m':5,'15m':15,'30m':30,'1h':60,'2h':120,'4h':240,'6h':360}
M=60000
def agg(X):
    n=len(X)
    if not n: return 'n   0'
    w=sum(1 for x in X if x['r']>0); s=sum(x['r'] for x in X)
    return 'n %3d win %3.0f%% avgR %+.2f sumR %+7.2f'%(n,100.0*w/n,s/n,s)
print('bounce trades since t0:',len(L),collections.Counter(v['tf'] for v in L))

for W in (60,240):
    pairs=collections.Counter()
    for a in L:
        for b in L:
            if tfm[a['tf']]<tfm[b['tf']] and a['S']==b['S'] and a['side']==b['side'] and abs(a['t_in']-b['t_in'])<=W*M: pairs[(a['tf'],b['tf'])]+=1
    print('W=%dmin pairs (lower,higher):'%W,dict(sorted(pairs.items())))
print('== for each trade: another-TF entry of same sym+side within W (relation) ==')
for W in (60,240):
    for T in ('5m','15m','30m','1h','4h'):
        X=[x for x in L if x['tf']==T]
        grp={'alone':[],'lower_before':[],'lower_after':[],'higher_before':[],'higher_after':[]}
        for a in X:
            rel=set()
            for b in L:
                if b is a or b['S']!=a['S'] or b['side']!=a['side'] or b['tf']==T: continue
                dt=b['t_in']-a['t_in']
                if abs(dt)>W*M: continue
                low=tfm[b['tf']]<tfm[T]
                rel.add(('lower' if low else 'higher')+('_before' if dt<=0 else '_after'))
            if not rel: grp['alone'].append(a)
            for r in rel: grp[r].append(a)
        print('W=%d %s:'%(W,T),' | '.join('%s %s'%(k,agg(v)) for k,v in grp.items() if v and (k=='alone' or len(v)>=3)))
imp=[]
for a in L:
    for b in L:
        if tfm[b['tf']]>tfm[a['tf']] and a['S']==b['S'] and a['side']==b['side'] and abs(a['t_in']-b['t_in'])<=240*M:
            pa,pb=float(a['entry']),float(b['entry'])
            better=(pb-pa)/pa*100 if a['side']=='long' else (pa-pb)/pa*100
            imp.append((better,(b['t_in']-a['t_in'])/M,a['r'],b['r'],a['rp'],a['tf'],b['tf']))
print('all lower/higher pairs <=4h:',len(imp))
print('lower-TF entry better than higher-TF entry by pct: median %.3f ; lower better in %.0f%% ; higher enters later in %.0f%%'%(st.median(x[0] for x in imp),100.0*sum(1 for x in imp if x[0]>0)/len(imp),100.0*sum(1 for x in imp if x[1]>0)/len(imp)))
print('median improvement in units of lower-TF stop (R): %.2f'%st.median(-x[0]/x[4] for x in imp))
print('avgR lower %+.2f  avgR higher %+.2f'%(st.mean(x[2] for x in imp),st.mean(x[3] for x in imp)))
