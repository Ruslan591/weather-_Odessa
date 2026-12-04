import json,collections,statistics as st
rows=[]
for l in open('/opt/trading-bot/positions_regr/shadow_paths.jsonl',encoding='utf-8',errors='ignore'):
    try: rows.append(json.loads(l))
    except Exception: pass
print('rows',len(rows))
print('by tf/kind',sorted(collections.Counter((r['tf'],r['kind']) for r in rows).items()))
print('reason',collections.Counter(r['reason'] for r in rows))
print('step',collections.Counter(r['step'] for r in rows))
for r in rows[:2]+[x for x in rows if x['tf']=='15m'][:2]:
    print({k:(v if k!='hlc' else (len(v),v[:3],v[-2:])) for k,v in r.items()})
# conventions: min of l and max of h in R vs final r
for tf in ('5m','15m'):
    L=[r for r in rows if r['tf']==tf and r['kind']=='bounce']
    print(tf,'n',len(L),'reasons',collections.Counter(r['reason'] for r in L))
    wins=[r for r in L if r['r']>0]; print(' win r values',sorted(round(r['r'],2) for r in wins)[:40])
    print(' loss r values',sorted(round(r['r'],2) for r in L if r['r']<=0)[:12])
    print(' stop% (risk/entry) pcts',sorted(round(100*float(r['risk'])/float(r['entry']),2) for r in L)[::max(1,len(L)//12)])
    # max h and min l in R
    mh=[max(b[1] for b in r['hlc']) for r in L if r['hlc']]; ml=[min(b[2] for b in r['hlc']) for r in L if r['hlc']]
    print(' maxH R quantiles',[round(x,2) for x in sorted(mh)[::max(1,len(mh)//8)]],'minL',[round(x,2) for x in sorted(ml)[::max(1,len(ml)//8)]])
