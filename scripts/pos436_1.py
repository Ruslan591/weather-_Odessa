import json, time, subprocess
now=int(time.time()*1000)
ps=json.load(open('/opt/trading-bot/positions_regr/positions.json'))
op=[p for p in ps if p.get('status')=='open']
print('now %s open %d' % (time.strftime('%H:%M:%S',time.gmtime(now/1000)), len(op)))
for p in op:
    cl=(now//60000)*60000-60000
    print('#%s %s %s t_in %s entry %s stop %s tp %s armed %s lag_candles %.1f s' % (p['id'],p['sym'],p['side'],time.strftime('%m-%d %H:%M',time.gmtime(p['t_in']/1000)),p.get('entry'),p.get('stop'),p.get('tp'),p.get('armed'),(cl-p['last_t'])/1000.0))
def sh(c): return subprocess.run(c,shell=True,capture_output=True,text=True).stdout
print(sh("journalctl -u pos-tracker-regr.service --since '-20min' --no-pager | grep -E 'sync|err' | tail -12"))
print(sh("systemctl is-active pos-tracker-regr.service chan-orders-regr.service tg-bot-regr.service live-web.service"))
