import os, sys, json, copy
sys.path.insert(0, '/opt/trading-bot/positions'); os.environ['POS_DIR'] = '/opt/trading-bot/positions_regr'
import pos
pos.decisions.auto = lambda *a, **k: None
d = json.load(open('/opt/trading-bot/positions_regr/shadow.json')); cf = [x for x in d['items'] if x.get('id') == 733][0]['cf']
p = copy.deepcopy(cf)
for k in ('exit', 't_out', 'reason', 'net_pct', 'r_mult', 'pnl_usd', 'parts', 'rem', 'tp1_done', 'tp1_t', 'be2_done', 'be2_t', 'armed_t', 'trail_t', 'sr_t', 'mfe_pct', 'mae_pct', 'tl'): p.pop(k, None)
p.update(status='open', stop=p['stop0'], armed=False, trail_act=False, hi=p['entry'], lo=p['entry'], last_t=(p['t_in'] // 60000) * 60000)
ks = pos.kl(cf['sym'], '1m', 1000, p['last_t'] + 60000)
for k in ks:
    if int(k[0]) >= cf['t_out']: break
    pos.step(p, k); p['last_t'] = int(k[0])
    if p['status'] != 'open': break
print('wrapper test: exit match', abs(p['exit'] - cf['exit']) < 1e-12, 't_out match', p['t_out'] == cf['t_out'], 'tl events', len(p.get('tl', [])), [e['k'] for e in p.get('tl', [])][:14], 'has step_raw', hasattr(pos, '_step_raw'))
json.dumps(p)
