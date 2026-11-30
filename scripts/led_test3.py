import json, os, shutil, importlib.util
PD = '/opt/trading-bot/positions_regr'
sp = importlib.util.spec_from_file_location('n3', '/tmp/shadow_ledger_min3.py'); M = importlib.util.module_from_spec(sp); sp.loader.exec_module(M)
def run(tag, mods):
    td = '/tmp/lt3_' + tag; jd = td + '_jd'; shutil.rmtree(td, ignore_errors=True); shutil.rmtree(jd, ignore_errors=True); os.makedirs(td); os.makedirs(jd)
    for f in ('shadow.json', 'shadow_cfg.json'): os.symlink(PD + '/' + f, td + '/' + f)
    c = json.load(open(PD + '/shadow_bal.json')); c.update(mods); json.dump(c, open(td + '/shadow_bal.json', 'w'))
    shutil.copy2('/opt/trading-bot/live/data/shadow_bal_trades.json', jd); shutil.copy2('/opt/trading-bot/live/data/fapi_filters.json', jd)
    os.environ['LEDGER_JOURNAL_DIR'] = jd
    M._CACHE['mt'] = None; M._FIL['m'] = {}; M._FIL['ts'] = 0
    return M.compute(td)
def show(t, o, st):
    print('==', t)
    for ln in o['lines']:
        ns = [x[11] for x in ln['tl']] or [0]
        print('  %-3s bal %7.3f pnl %+6.3f (%+5.1f%%) trades %2d wins %2d open %d | skipped rule %3d slots/margin %2d | stake avg %.1f max %.1f | risk avg %s max %s over %s%s' % (ln['k'], ln['bal'], ln['pnl'], 100*ln['pnl']/st, ln['closed'], ln['wins'], ln['open'], ln['skip_rule'], ln['skip_slots'], sum(ns)/len(ns), max(ns), ln.get('risk_avg'), ln.get('risk_max'), ln.get('risk_over'), (' | need %.1f' % ln['full']['need']) if ln.get('full') else ''))
base = {'stake_mode': 'min', 'grow': True, 'min_buf': 1.1, 'risk_cap_pct': 1.0}
ex = ['BTC', 'LINK', 'LTC']
for st in (10.0, 20.0):
    show('start %.0f, excluded %s' % (st, ex), run('s%d' % st, dict(base, start=st, skip_syms=ex)), st)
show('start 10, nothing excluded (reference)', run('ref', dict(base, start=10.0, skip_syms=[])), 10.0)
o = run('rows', dict(base, start=10.0, skip_syms=ex)); l2 = [l for l in o['lines'] if l['k'] == 'l2'][0]
print('tl row sample (l2):', l2['tl'][-1] if l2['tl'] else None)
print('skip_syms in out:', o.get('skip_syms'))
