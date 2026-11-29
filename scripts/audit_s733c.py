import json, time, urllib.request
d = json.load(open('/opt/trading-bot/positions_regr/shadow.json'))
it = [x for x in d['items'] if x.get('sn') == 733 or x.get('id') == 733 or str(x.get('sn')) == '733'][0]
ms = lambda t: time.strftime('%m-%d %H:%M:%S', time.gmtime(t/1000))
for k in ['id','sn','sym','side','tf','kind','status','t_sig','t0','t_end','why','target','mid']:
    print(k, it.get(k))
for k in ['o','o0','cf','var','ev','plan','b1','w']:
    v = it.get(k)
    if isinstance(v, dict):
        print('##', k, 'dict keys', sorted(v.keys())[:60])
    else:
        print('##', k, type(v).__name__, str(v)[:300])
cands = []
for k in ['o','o0','cf','var']:
    v = it.get(k)
    if isinstance(v, dict):
        for kk in ('p','pb'):
            if isinstance(v.get(kk), dict): cands.append((k+'.'+kk, v[kk]))
        if 'entry' in v: cands.append((k, v))
    if k == 'var' and isinstance(v, dict):
        for kk, vv in v.items():
            if isinstance(vv, dict):
                for k3 in ('p',):
                    if isinstance(vv.get(k3), dict): cands.append(('var.'+kk+'.p', vv[k3]))
for name, p in cands:
    print('==== candidate', name)
    for k in ['sym','side','t_in','t_out','entry','exit','stop0','stop','tp','R','R_pct','reason','net_pct','r_mult','armed','armed_t','trail_act','trail_t','trail_dist','fee_in','fee_tp','hi','lo','mfe_pct','mae_pct','last_t','be_px','lock_px','tp1_done','rem','status']:
        if k in p:
            v = p[k]
            if k in ('t_in','t_out','armed_t','trail_t') and v: v = '%s (%s)' % (v, ms(v))
            print(' ', k, v)
    for hk in ('sw_hist','ext_hist'):
        h = p.get(hk) or []
        print(' ', hk, len(h))
        for x in h[-20:]: print('    ', x)
