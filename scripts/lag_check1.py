import json, time, subprocess
now=int(time.time()*1000)
print('now', time.strftime('%H:%M:%S', time.gmtime(now/1000)), 'sec into minute %.1f' % ((now%60000)/1000.0))
ps=json.load(open('/opt/trading-bot/positions_regr/positions.json'))
op=[p for p in ps if p.get('status')=='open']
print('regr positions total', len(ps), 'open', len(op))
for p in op:
    closed_last = (now//60000)*60000-60000   # open time of last fully closed 1m candle
    print(' open #%s %s %s last_t lag %.1f s stop %s armed %s trail %s' % (p['id'], p['sym'], p['side'], (closed_last-p['last_t'])/1000.0, p.get('stop'), p.get('armed'), p.get('trail_act')))
d=json.load(open('/opt/trading-bot/positions_regr/shadow.json'))
n=0
for it in d['items']:
    for k in ('p','pb','cf'):
        p=it.get(k)
        if isinstance(p,dict) and p.get('status')=='open':
            n+=1
            if n<=6:
                closed_last=(now//60000)*60000-60000
                print(' shadow open', it.get('sn'), k, p.get('sym'), 'lag %.1f s' % ((closed_last-p['last_t'])/1000.0))
print('shadow open lines', n)
def sh(c): return subprocess.run(c,shell=True,capture_output=True,text=True).stdout
print(sh("journalctl -u chan-orders-regr.service --since '-30min' --no-pager 2>/dev/null | grep -i 'cycle ' | tail -5").encode('ascii','replace').decode())
print(sh("journalctl -u pos-tracker-regr.service --since '-30min' --no-pager 2>/dev/null | tail -3").encode('ascii','replace').decode())
t0=time.time()
import urllib.request
for i in range(3):
    t1=time.time(); urllib.request.urlopen('https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=2',timeout=10).read(); print('REST klines ms %.0f' % ((time.time()-t1)*1000))
