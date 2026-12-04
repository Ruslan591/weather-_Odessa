import json,os,datetime,glob,collections
P='/opt/trading-bot/positions_regr/'
d=json.load(open('/opt/trading-bot/live/data/shadow_bal_trades.json'))
nk={v['id']:v for v in d.values() if not v.get('kind')}
ts=lambda ms: datetime.datetime.fromtimestamp(ms/1000,datetime.timezone.utc).strftime('%d.%m %H:%M')
ts_=[]; 
for l in open(P+'shadow_in.jsonl',encoding='utf-8',errors='ignore'):
    try: o=json.loads(l); ts_.append(o['t'])
    except Exception: pass
print('shadow_in t range',ts(min(ts_)),ts(max(ts_)), 'n',len(ts_))
l0=open(P+'shadow_in.jsonl',encoding='utf-8',errors='ignore').readline()[:700]; print('sample',l0)
tot=0
for tf in os.listdir(P+'shadow_scan'):
    fs=glob.glob(P+'shadow_scan/%s/*'%tf); tot+=len(fs)
    if fs: 
        mt=sorted(os.path.getmtime(f) for f in fs)
        print(tf,len(fs),datetime.datetime.fromtimestamp(mt[0],datetime.timezone.utc).strftime('%d.%m %H:%M'),datetime.datetime.fromtimestamp(mt[-1],datetime.timezone.utc).strftime('%d.%m %H:%M'),os.path.basename(fs[0]))
# paths
n=0;hit=0;keys=None
for l in open(P+'shadow_paths.jsonl',encoding='utf-8',errors='ignore'):
    try: o=json.loads(l)
    except Exception: continue
    n+=1; keys=keys or sorted(o.keys())
    if str(o.get('id')) in nk: hit+=1
print('paths',n,keys,'hits',hit)
# the old backup of shadow.json
for f in glob.glob(P+'shadow.json.bak*'): print('bak',f,os.path.getsize(f))
# decisions / other files mentioning an id with sym
one=list(nk.values())[0]; print('example no-kind',one)
