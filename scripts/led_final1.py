import json, os, time, shutil, importlib.util
PD = '/opt/trading-bot/positions_regr'; td = '/tmp/ledfinal'; jd = td + '_jd'
shutil.rmtree(td, ignore_errors=True); shutil.rmtree(jd, ignore_errors=True); os.makedirs(td); os.makedirs(jd)
for f in ('shadow.json', 'shadow_cfg.json', 'shadow_bal.json'):
    if os.path.exists(PD + '/' + f): os.symlink(PD + '/' + f, td + '/' + f)
shutil.copy2('/opt/trading-bot/live/data/shadow_bal_trades.json', jd); shutil.copy2('/opt/trading-bot/live/data/fapi_filters.json', jd)
os.environ['LEDGER_JOURNAL_DIR'] = jd
sp = importlib.util.spec_from_file_location('led', '/opt/trading-bot/positions/shadow_ledger.py'); L = importlib.util.module_from_spec(sp); sp.loader.exec_module(L)
o = L.compute(td)
print('cfg: start %.2f mode %s grow %s buf %s t0 %s UTC' % (o['start'], o['mode'], o['grow'], o['min_buf'], time.strftime('%d.%m %H:%M:%S', time.gmtime(o['t0']/1000))))
for ln in o['lines']:
    ns = [x[11] for x in ln['tl']]; full = ln.get('full')
    print('%-3s bal %7.3f pnl %+7.3f (%+5.1f%%) trades %2d wins %2d open %d skip(rule %d, slots %d) stake min %.1f avg %.1f max %.1f%s' % (ln['k'], ln['bal'], ln['pnl'], 100*ln['pnl']/o['start'], ln['closed'], ln['wins'], ln['open'], ln['skip_rule'], ln['skip_slots'], min(ns) if ns else 0, sum(ns)/len(ns) if ns else 0, max(ns) if ns else 0, (' | need %.1f' % full['need']) if full else ''))
l2 = [l for l in o['lines'] if l['k'] == 'l2'][0]
by = {}
for x in l2['tl']:
    by.setdefault(x[2], []).append(x[11])
print('l2 stakes by coin (max):', sorted(((k, round(max(v), 1), len(v)) for k, v in by.items()), key=lambda z: -z[1])[:10])
print('l2 open now:', l2['open_list'])
