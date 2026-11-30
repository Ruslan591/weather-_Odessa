echo "== tg-bot-regr unit"; systemctl cat tg-bot-regr.service 2>/dev/null | grep -v '^#' | cut -c1-220
echo "== who imports tg_shadow / calls pos.step"; grep -ln "tg_shadow\|pos\.step\|\bstep(" /opt/trading-bot/positions/*.py | tr '\n' ' '; echo
echo "== services ExecStart for shadow tick"; for u in chan-orders-regr tg-shadow-scan tg-bot-regr pos-tracker-regr; do echo "$u: $(systemctl show $u.service -p ExecStart | sed 's/.*path=//; s/ ;.*//')"; done
echo "== live_web compute call sites"; grep -n "SL.compute\|compute(" /opt/trading-bot/live/live_web.py | cut -c1-200
echo "== venv import test"; cd /opt/trading-bot/positions && POS_DIR=/opt/trading-bot/positions_regr /opt/tg-notify/venv/bin/python -c "import pos, tg_notify; print('pos+tg_notify import ok', pos.__file__)" 2>&1 | tail -2
echo "== env chats"; python3 - <<'PY'
import os
for f in ('/opt/tg-notify/.env','/opt/tg-notify/tg.env'):
    if os.path.exists(f):
        for l in open(f):
            k=l.split('=')[0].strip()
            if k.startswith('TG_CHAT') or k in ('TG_USER_ID',): print(f, k, '=', l.split('=',1)[1].strip()[:6]+'...')
PY
ls -la /opt/trading-bot/positions_regr | grep -E "tg_journal|tg_live|tg_msgs" | cut -c1-120
