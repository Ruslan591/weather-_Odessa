import json, os, sys, glob, time, math, shutil, importlib.util, urllib.request, collections
now = int(time.time() * 1000)
PD = '/opt/trading-bot/positions_regr'
# ---- part 1: item 436
d = json.load(open(PD + '/shadow.json'))
hit = [x for x in d['items'] if x.get('sn') == 436 or str(x.get('sn')) == '436' or x.get('id') == 436]
print('items with 436:', len(hit))
cl = (now // 60000) * 60000 - 60000
for x in hit[:3]:
    print('id %s sn %s sym %s side %s tf %s kind %s status %s var %s' % (x.get('id'), x.get('sn'), x.get('sym'), x.get('side'), x.get('tf'), x.get('kind'), x.get('status'), x.get('var')))
    for k in ('p', 'pb', 'cf'):
        p = x.get(k)
        if isinstance(p, dict):
            print('  %s status %s t_in %s entry %s stop %s armed %s last_t lag %.0f s reason %s net %s' % (k, p.get('status'), time.strftime('%m-%d %H:%M', time.gmtime(p['t_in'] / 1000)) if p.get('t_in') else None, p.get('entry'), p.get('stop'), p.get('armed'), (cl - p.get('last_t', 0)) / 1000.0, p.get('reason'), p.get('net_pct')))
# ---- part 2: ledger
cands = glob.glob('/opt/trading-bot/**/shadow_ledger.py', recursive=True)
print('ledger modules', cands)
spec = importlib.util.spec_from_file_location('shadow_ledger', cands[0]); L = importlib.util.module_from_spec(spec); spec.loader.exec_module(L)
tmpd = '/tmp/ledgerjd'; os.makedirs(tmpd, exist_ok=True)
for f in glob.glob('/opt/trading-bot/live/data/shadow_bal_trades.json'): shutil.copy2(f, tmpd)
os.environ['LEDGER_JOURNAL_DIR'] = tmpd
L.LEDGER_JD = tmpd
cap = []; orig = L._simulate
def rec(trades, start, stake, lev, slot_eq, min_slots, one_sym=False, max_side=None):
    if len(cap) < 2: cap.append(list(trades))
    return orig(trades, start, stake, lev, slot_eq, min_slots, one_sym, max_side)
L._simulate = rec
out = L.compute(PD)
F, N = cap[0], cap[1]
cfg = json.load(open(PD + '/shadow_bal.json'))
start = float(cfg['start']); stake = float(cfg.get('stake', 6)); lev = float(cfg.get('lev', 5)); slot_eq = float(cfg.get('slot_eq', 2)); min_slots = int(cfg.get('min_slots', 3))
t0 = int(cfg['t0']); days = (now - t0) / 86400000.0
print('cfg start %.2f stake %.1f lev %.0f slot_eq %.1f min_slots %d span %.1f days; trades F %d N %d' % (start, stake, lev, slot_eq, min_slots, days, len(F), len(N)))
print('card lines:')
for ln in out['lines']:
    print('  %s taken %d wins %d pnl %.3f need %s' % (ln['k'], ln['taken'], ln['wins'], ln['pnl'], (ln.get('full') or {}).get('need')))
# ---- exchange filters
def get(u): return json.load(urllib.request.urlopen(u, timeout=25))
M = {}
for s in get('https://fapi.binance.com/fapi/v1/exchangeInfo')['symbols']:
    if s.get('quoteAsset') != 'USDT' or s.get('contractType') != 'PERPETUAL' or s.get('status') != 'TRADING': continue
    f = {x['filterType']: x for x in s['filters']}
    M[s['symbol']] = (float(f['LOT_SIZE']['stepSize']), float(f['LOT_SIZE']['minQty']), float(f.get('MIN_NOTIONAL', {}).get('notional', 5)))
def minviable(sym, price):
    s = str(sym).upper(); s = s if s.endswith('USDT') else s + 'USDT'; mult = 1.0
    if s not in M and s.replace('USDT', '') and ('1000' + s) in M: s = '1000' + s; mult = 1000.0
    if s not in M or not price: return None
    step, minq, minn = M[s]; pr = float(price) * mult
    q = max(stake / pr, minq, minn * 1.02 / pr)
    q = math.ceil(q / step - 1e-9) * step
    while q * pr < minn * 1.02: q += step
    return q * pr
def sim(trades, start_, one_sym=False, max_side=None, nkey='_n'):
    bal = float(start_); opn = []; taken = skipped = skip_rule = wins = maxc = 0
    for tr in sorted(trades, key=lambda x: x['t_in']):
        for o in sorted([o for o in opn if o['t_out'] is not None and o['t_out'] <= tr['t_in']], key=lambda o: o['t_out']):
            bal += o[nkey] * o['net_pct'] / 100.0; wins += 1 if o['net_pct'] > 0 else 0; opn.remove(o)
        slots = max(min_slots, int(bal // slot_eq)); m = tr[nkey] / lev; used = sum(o[nkey] / lev for o in opn)
        if (one_sym and any(o.get('sym') == tr.get('sym') for o in opn)) or (max_side and sum(1 for o in opn if o.get('side') == tr.get('side')) >= max_side):
            skipped += 1; skip_rule += 1; continue
        if len(opn) < slots and bal - used >= m: opn.append(tr); taken += 1; maxc = max(maxc, len(opn))
        else: skipped += 1
    for o in sorted([o for o in opn if o['t_out'] is not None], key=lambda o: o['t_out']):
        bal += o[nkey] * o['net_pct'] / 100.0; wins += 1 if o['net_pct'] > 0 else 0; opn.remove(o)
    return dict(bal=bal, pnl=bal - start_, taken=taken, wins=wins, skip_slots=skipped - skip_rule, maxc=maxc, open=len(opn))
def need(trades, one_sym, max_side):
    lo = 1.0; r = sim(trades, lo, one_sym, max_side)
    if r['skip_slots'] == 0: return lo, r
    hi = 2.0
    while sim(trades, hi, one_sym, max_side)['skip_slots'] and hi < 1e6: hi *= 2
    for _ in range(40):
        mid = (lo + hi) / 2
        if sim(trades, mid, one_sym, max_side)['skip_slots'] == 0: hi = mid
        else: lo = mid
    hi = round(hi + 0.005, 2); return hi, sim(trades, hi, one_sym, max_side)
# sanity: reproduce the card with uniform stake
for T in (F, N):
    for r in T: r['_n'] = stake
chk = sim(N, start, False, None); print('sanity n-line mine: taken %d pnl %.3f (card above)' % (chk['taken'], chk['pnl']))
chk = sim(N, start, True, 2); print('sanity l2 mine: taken %d pnl %.3f' % (chk['taken'], chk['pnl']))
scen = [('A all coins, min size each', lambda s, n: True), ('B no BTC', lambda s, n: not str(s).upper().startswith('BTC')),
        ('C no BTC/ETH/LINK/LTC', lambda s, n: str(s).upper().replace('USDT', '') not in ('BTC', 'ETH', 'LINK', 'LTC')),
        ('D only size<=7$ (6$ ok)', lambda s, n: n <= 7.0)]
LN = [('f', F, False, None), ('n', N, False, None), ('l3', N, True, 3), ('l2', N, True, 2), ('l1', N, True, 1)]
res = {}
for name, pred in scen:
    row = []
    for k, T, os_, ms in LN:
        TT = []; excl = 0
        for r in T:
            n = minviable(r.get('sym'), r.get('entry'))
            if n is None: excl += 1; continue
            n = max(stake, n)
            if not pred(r.get('sym'), n): excl += 1; continue
            q = dict(r); q['_n'] = n; TT.append(q)
        nd, rr = need(TT, os_, ms)
        row.append((k, len(TT), rr['taken'], rr['maxc'], nd, rr['pnl'], rr['wins']))
    res[name] = row
print('SCENARIO  line: trades_in taken maxc need$ pnl$ roi%% (over %.1f days)' % days)
for name, row in res.items():
    print('== ' + name)
    for k, nin, tk, mc, nd, pnl, w in row:
        print('  %-2s in %3d taken %3d maxc %2d need %8.2f pnl %+9.2f roi %+7.1f%% wr %2.0f%%' % (k, nin, tk, mc, nd, pnl, 100.0 * pnl / nd if nd else 0, 100.0 * w / tk if tk else 0))
szs = collections.Counter()
for r in N:
    n = minviable(r.get('sym'), r.get('entry'))
    if n and n > 7: szs[str(r.get('sym')).upper().replace('USDT', '')] = max(szs[str(r.get('sym')).upper().replace('USDT', '')], round(n, 1))
print('min viable size >7$ by coin:', dict(szs))
