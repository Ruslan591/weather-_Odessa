echo "== /opt/tg-notify"; ls /opt/tg-notify | head -40
echo "== units exec"; for u in tg-shadow-scan chan-orders-regr pos-tracker-regr; do systemctl cat $u.service 2>/dev/null | grep -E "ExecStart|WorkingDirectory|Environment" | cut -c1-200 | sed "s/^/$u: /"; done
echo "== step callers in tg-notify"; grep -ln "pos\.step\|tg_shadow" /opt/tg-notify/*.py | tr '\n' ' '; echo
echo "== which dir has tg_shadow.py"; ls -la /opt/trading-bot/positions/tg_shadow*.py /opt/tg-notify/tg_shadow*.py 2>&1 | cut -c1-120
