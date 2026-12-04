import json,statistics as st
d=json.load(open('/opt/trading-bot/live/data/shadow_bal_trades.json'))
t0=1795672800000
# fee estimate from stop-outs: net = -(rp) - fee
fees=[(-v['net_pct']-v['rp']) for v in d.values() if v.get('r') is not None and v.get('rp') and v['r']<=-1.0 and v['r']>-1.6]
print('fee estimate %% median %.3f  n %d'%(st.median(fees),len(fees)))
FEE=st.median(fees)
def agg(L):
    n=len(L)
    if not n: return 'n 0'
    w=sum(1 for x in L if x['r']>0); 
    return 'n %3d  win %3.0f%%  avgR %+.2f  sumR %+7.2f  avg net%% %+.2f'%(n,100.0*w/n,sum(x['r'] for x in L)/n,sum(x['r'] for x in L),sum(x['net_pct'] for x in L)/n)
for tf in ('5m','15m','1h'):
    L=[v for v in d.values() if v.get('r') is not None and v.get('kind')=='bounce' and v['tf']==tf and v['t_in']>=t0 and v.get('rp')]
    if tf=='5m': cuts=[0,0.5,0.6,0.8,1.0,99]
    elif tf=='15m': cuts=[0,0.5,0.7,1.0,99]
    else: cuts=[0,1.5,3,5,99]
    print('== bounce',tf,'since t0 by stop size (rp pct), fee share = %.2f/stop'%FEE)
    for a,b in zip(cuts,cuts[1:]):
        S=[v for v in L if a<=v['rp']<b]
        if S: print(' stop %.1f-%.1f%%'%(a,b if b<99 else 99),agg(S),' fee_R %.2f'%(FEE/st.mean(v['rp'] for v in S)))
# path simulation for 5m bounces
rows=[]
for l in open('/opt/trading-bot/positions_regr/shadow_paths.jsonl',encoding='utf-8',errors='ignore'):
    try: r=json.loads(l)
    except Exception: continue
    if r['tf']=='5m' and r['kind']=='bounce' and r.get('risk') and r.get('hlc'): rows.append(r)
print('== path sim 5m bounce, n',len(rows),'actual avgR %+.2f'%(sum(r['r'] for r in rows)/len(rows)),'win %.0f%%'%(100.0*sum(1 for r in rows if r['r']>0)/len(rows)))
def sim(r,F,T):
    S=100.0*float(r['risk'])/float(r['entry']); S2=max(S,F); k=S/S2
    for b in r['hlc']:
        h,l,c=b[1]*k,b[2]*k,b[3]*k
        if l<=-1.0: return -1.0-FEE/S2,'stop'
        if h>=T: return T-FEE/S2,'tp'
    return r['hlc'][-1][3]*k-FEE/S2,'open'
print('floor%  T    n  resolved  win%  avgR   sumR   (unresolved use last close)')
for F in (0,0.5,0.75,1.0,1.5):
    for T in (0.8,1.0,1.5,2.0):
        res=[sim(r,F,T) for r in rows]; n=len(res); ro=sum(1 for x in res if x[1]!='open'); w=sum(1 for x in res if x[0]>0)
        print('%5.2f %4.1f %4d %4d %5.0f%% %+.2f %+7.2f'%(F,T,n,ro,100.0*w/n,sum(x[0] for x in res)/n,sum(x[0] for x in res)))
