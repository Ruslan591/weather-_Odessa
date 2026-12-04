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
# 1) pairs same sym+side, different tf, entry within W
for W in (15,60,240):
    pairs=collections.Counter()
    for a in L:
        for b in L:
            if a['tf']<b['tf'] and tfm[a['tf']]<tfm[b['tf']] and a['S']==b['S'] and a['side']==b['side'] and abs(a['t_in']-b['t_in'])<=W*M: pairs[(a['tf'],b['tf'])]+=1
    print('W=%dmin pairs'%W,dict(pairs))
# 2) 5m trades: with / without a higher-TF same-sym same-side entry that came BEFORE (within W)
base=[x for x in L if x['tf']=='5m']
for W in (30,120,360):
    for hi in (('15m','30m','1h','2h','4h','6h'),('15m',),('30m','1h'),('1h','2h','4h','6h')):
        yes=[];no=[]
        for a in base:
            hit=any(b['tf'] in hi and b['S']==a['S'] and b['side']==a['side'] and a['t_in']-W*M<=b['t_in']<=a['t_in'] for b in L)
            (yes if hit else no).append(a)
        if len(yes)>=3: print('5m, higher',hi,'entered <=%dmin before:'%W,'WITH',agg(yes),'| WITHOUT',agg(no))
# 3) 5m trades where a higher TF entry occurs AFTER within W (5m first)
for W in (60,240):
    yes=[];no=[]
    for a in base:
        hit=any(tfm[b['tf']]>5 and b['S']==a['S'] and b['side']==a['side'] and a['t_in']<b['t_in']<=a['t_in']+W*M for b in L)
        (yes if hit else no).append(a)
    print('5m, higher TF enters AFTER within %dmin:'%W,'WITH',agg(yes),'| WITHOUT',agg(no))
# 4) price improvement: for each pair (5m a, higher b) same sym/side within 4h, entry price diff in %, long better if lower
imp=[];lag=[]
for a in base:
    for b in L:
        if tfm[b['tf']]>5 and b['S']==a['S'] and b['side']==a['side'] and abs(a['t_in']-b['t_in'])<=240*M:
            pa,pb=float(a['entry']),float(b['entry'])
            better=(pb-pa)/pa*100 if a['side']=='long' else (pa-pb)/pa*100   # >0: 5m entry better than higher-TF entry
            imp.append((better,(b['t_in']-a['t_in'])/M,a['r'],b['r'],b['tf']))
print('pairs 5m vs higher (<=4h):',len(imp))
if imp:
    print('5m entry better than higher-TF entry by %% (median) %.3f  share 5m better %.0f%%'%(st.median(x[0] for x in imp),100.0*sum(1 for x in imp if x[0]>0)/len(imp)))
    print('lag higher minus 5m, min: median %.0f'%st.median(x[1] for x in imp),' share higher enters after 5m %.0f%%'%(100.0*sum(1 for x in imp if x[1]>0)/len(imp)))
    print('avg R 5m side %+.2f  avg R higher side %+.2f'%(st.mean(x[2] for x in imp),st.mean(x[3] for x in imp)))
