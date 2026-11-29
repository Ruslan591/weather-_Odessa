echo "== mode"; cat /opt/trading-bot/positions_regr/tg_mode.json 2>&1 | head -c 600; echo
echo "== watches"; python3 - <<'PY'
import json
try:
    w=json.load(open('/opt/trading-bot/positions_regr/tg_watch.json'))
    L=w if isinstance(w,list) else w.get('items', w.get('watches', w))
    print(type(w).__name__, len(L) if hasattr(L,'__len__') else '')
    if isinstance(L,dict): L=list(L.values())
    for x in L[:8]:
        if isinstance(x,dict): print({k:x.get(k) for k in ('sym','side','tf','status','keep','updates','express') if k in x})
except Exception as e: print('err',e)
PY
echo "== services running"
systemctl list-units --type=service --state=running --no-pager --no-legend | awk '{print $1}' | grep -v -E '^(systemd|dbus|ssh|cron|rsyslog|snap|polkit|unattended|getty|multipathd|networkd|chrony|irqbalance|user@|udisks|ModemManager|packagekit|accounts|oracle|iscsid|lvm|open-iscsi)' 
echo "== memory"; free -m | sed -n 1,2p
echo "== top mem/cpu"; ps -eo pid,pcpu,rss,etime,args --sort=-rss | head -16 | cut -c1-150
echo "== listening"; ss -ltnp 2>/dev/null | awk '{print $4, $6}' | grep -E ':(80|81|82|18|8)[0-9]+' | sort | head -30
echo "== enabled units of project"; systemctl list-unit-files --no-pager --no-legend | grep -E 'bot|wall|sezon|classic|genetic|panel|scan|live|tg|chan|acct|obbot|pos|watch|listing|wf|macd' | awk '{print $1,$2}'
