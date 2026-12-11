import json,datetime,collections,os
d=json.load(open('/opt/trading-bot/live/data/shadow_bal_trades.json'))
T0=1795672800000
A=[v for v in d.values() if v.get('r') is not None and v['t_in']>=T0]
f=lambda t:datetime.datetime.fromtimestamp(t/1000,datetime.timezone.utc).strftime('%d.%m %H:%M')
print('last t_in per tf/kind')
m={}
for v in A:
    k=(v['tf'],v.get('kind'))
    if k not in m or v['t_in']>m[k]: m[k]=v['t_in']
for k in sorted(m,key=str): print(k,f(m[k]))
for p in ('/opt/trading-bot/positions_regr/shadow_cfg.json','/opt/trading-bot/positions_regr/shadow_bal.json'):
    try: print(p,open(p).read()[:1500].replace('\n',' '))
    except Exception as e: print(p,e)
def agg(X):
    n=len(X)
    if not n: return 'n 0'
    w=sum(1 for x in X if x['r']>0); s=sum(x['r'] for x in X)
    return 'n %3d win %3.0f%% avgR %+.2f sumR %+.2f'%(n,100.0*w/n,s/n,s)
XO=int(datetime.datetime(2026,12,6,13,10,tzinfo=datetime.timezone.utc).timestamp()*1000)
KN=int(datetime.datetime(2026,12,7,12,0,tzinfo=datetime.timezone.utc).timestamp()*1000)
B5=[v for v in A if v['tf']=='5m' and v.get('kind')=='bounce']
print('5m bounce t_in<04.12',agg([v for v in B5 if v['t_in']<1796374800000]))
print('5m bounce 04.12-06.12 13:10',agg([v for v in B5 if 1796374800000<=v['t_in']<XO]))
print('5m bounce after 06.12 13:10 (target 1.2R)',agg([v for v in B5 if v['t_in']>=XO]))
print('5m bounce after 07.12 12:00',agg([v for v in B5 if v['t_in']>=KN]))
