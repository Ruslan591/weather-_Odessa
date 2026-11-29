import json, os, sys, time, shutil, importlib.util, glob
PD = '/opt/trading-bot/positions_regr'
def load_mod(path, name):
    sp = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m); return m
def prep(tag, cfg_mod):
    td = '/tmp/ledtest_' + tag; jd = td + '_jd'
    shutil.rmtree(td, ignore_errors=True); shutil.rmtree(jd, ignore_errors=True); os.makedirs(td); os.makedirs(jd)
    for f in ('shadow.json', 'shadow_cfg.json'):
        if os.path.exists(PD + '/' + f): os.symlink(PD + '/' + f, td + '/' + f)
    c = json.load(open(PD + '/shadow_bal.json')); c.update(cfg_mod); json.dump(c, open(td + '/shadow_bal.json', 'w'))
    j = '/opt/trading-bot/live/data/shadow_bal_trades.json'
    if os.path.exists(j): shutil.copy2(j, jd)
    os.environ['LEDGER_JOURNAL_DIR'] = jd
    return td, c
live = json.load(open(PD + '/shadow_bal.json'))
print('live cfg:', {k: live[k] for k in live if k in ('start','stake','lev','slot_eq','min_slots','t0','max_side','skip_tf','skip_regime')})
t0 = live['t0']; print('t0 UTC', time.strftime('%d.%m %H:%M:%S', time.gmtime(t0/1000)), '| +2h', time.strftime('%d.%m %H:%M:%S', time.gmtime(t0/1000 + 7200)), '| +3h', time.strftime('%d.%m %H:%M:%S', time.gmtime(t0/1000 + 10800)))
def show(title, out):
    print('==', title)
    for ln in out['lines']:
        ns = [x[11] for x in ln['tl'] if len(x) > 11] if ln.get('tl') else []
        full = ln.get('full')
        print('  %-3s bal %8.3f pnl %+8.3f taken %3d closed %3d open %2d skip rule %3d slots %3d wins %2d R %+6.2f%s%s' % (ln['k'], ln['bal'], ln['pnl'], ln['taken'], ln['closed'], ln['open'], ln['skip_rule'], ln['skip_slots'], ln['wins'], ln['r'],
              (' | stake min %.2f avg %.2f max %.2f' % (min(ns), sum(ns)/len(ns), max(ns))) if ns else '', (' | need %.2f pnl@need %+.2f' % (full['need'], full['pnl'])) if full else ''))
old = load_mod('/opt/trading-bot/positions/shadow_ledger.py', 'old_led')
td, c = prep('old', {})
show('OLD code, live cfg (start %.2f stake %.1f)' % (c['start'], c.get('stake', 6)), old.compute(td))
new = load_mod('/tmp/shadow_ledger_min1.py', 'new_led')
td, c = prep('same', {})
show('NEW code, old cfg (fixed mode, must equal OLD)', new.compute(td))
td, c = prep('new', {'start': 20.0, 'stake_mode': 'min', 'grow': True, 'min_buf': 1.1})
o = new.compute(td); show('NEW code, start 20, min stake per coin x growth', o)
td, c = prep('new2', {'start': 20.0, 'stake_mode': 'min', 'grow': False, 'min_buf': 1.1})
show('NEW code, start 20, min stake per coin, NO growth (reference)', new.compute(td))
print('filters cache symbols:', len(json.load(open('/tmp/ledtest_new_jd/fapi_filters.json'))['m']) if os.path.exists('/tmp/ledtest_new_jd/fapi_filters.json') else 'none')
