import json, glob, time, urllib.request, statistics as st
T0=time.time()
recs=[]
def add(p, src):
    if isinstance(p, dict) and p.get('status')=='closed' and p.get('reason') in ('stop','trail/BE') and p.get('t_out') and p.get('stop') and p.get('exit') and p.get('sym') and p.get('side'):
        recs.append((p['t_out'], src, p))
for f in glob.glob('/opt/trading-bot/positions*/positions.json'):
    try:
        for p in json.load(open(f)): add(p, 'pos')
    except Exception as e: print('err', f, e)
try:
    d=json.load(open('/opt/trading-bot/positions_regr/shadow.json'))
    for it in d.get('items', []):
        for k in ('p','cf','pb'):
            add(it.get(k), 'sh_'+k)
except Exception as e: print('err shadow', e)
seen=set(); uniq=[]
for t,s,p in sorted(recs, key=lambda x:-x[0]):
    key=(p['sym'], p['t_out'], round(p['exit'],10))
    if key in seen: continue
    seen.add(key); uniq.append((t,s,p))
print('candidates', len(uniq))
uniq=uniq[:45]
def trades(sym,a,b):
    out=[]; cur=a
    while cur<b and len(out)<20000:
        u='https://data-api.binance.vision/api/v3/aggTrades?symbol=%s&startTime=%d&endTime=%d&limit=1000'%(sym,cur,b)
        r=json.load(urllib.request.urlopen(u,timeout=20))
        if not r: break
        out+=r
        if len(r)<1000: break
        cur=r[-1]['T']+1
    return out
rows=[]
for t,s,p in uniq:
    if time.time()-T0>230: print('time guard'); break
    sym=p['sym'] if p['sym'].endswith('USDT') else p['sym']+'USDT'
    side=1 if p['side']=='long' else -1; stop=p['stop']; paper=p['exit']
    try: tr=trades(sym, p['t_out']-60000-1000, p['t_out']+1500)
    except Exception as e: print('fetch err', sym, e); continue
    c=[x for x in tr if p['t_out']-60000<=x['T']<=p['t_out']+1000]
    trig=None
    for i,x in enumerate(c):
        px=float(x['p'])
        if (side>0 and px<=stop) or (side<0 and px>=stop): trig=i; break
    if trig is None: rows.append((sym,'no-cross',None,None,None)); continue
    t_tr=c[trig]['T']
    res=[]
    for lat in (0,500,2000):
        nx=[x for x in tr if x['T']>=t_tr+lat]
        f=float(nx[0]['p']) if nx else float(c[trig]['p'])
        adv=-side*(f/paper-1)*100   # >0 means real fill worse than paper exit
        res.append(adv)
    Rp=p.get('R_pct') or 1
    rows.append((sym,p['reason'],res,Rp,p.get('t_out')))
    time.sleep(0.15)
ok=[r for r in rows if r[2]]
print('measured', len(ok), 'no-cross', len([r for r in rows if r[1]=='no-cross']))
for i,lat in enumerate((0,500,2000)):
    v=[r[2][i] for r in ok]; vr=[r[2][i]/r[3] for r in ok]
    if not v: continue
    v2=sorted(v)
    print('lat %4d ms: worse-than-paper %% mean %.3f median %.3f p90 %.3f max %.3f | in R mean %.3f max %.3f | share worse than 0.1%%: %.0f%%'%(lat, st.mean(v), st.median(v), v2[int(len(v2)*0.9)-1 if len(v2)>1 else 0], max(v), st.mean(vr), max(vr), 100.0*len([x for x in v if x>0.1])/len(v)))
print('worst 8 at 500ms (sym, reason, adv%, adv_in_R, t_out)')
for r in sorted(ok, key=lambda r:-r[2][1])[:8]:
    print(r[0], r[1], '%.3f'%r[2][1], '%.3f'%(r[2][1]/r[3]), time.strftime('%m-%d %H:%M',time.gmtime(r[4]/1000)))
