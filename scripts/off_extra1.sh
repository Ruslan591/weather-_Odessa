S=""; [ "$(id -u)" != "0" ] && S="sudo -n"
U="classicbot classicbook wfscan wfscan-panel macdtest-panel genetic-panel swingsweb acct-api-afd acct-api-combo pos-tracker-afd pos-tracker-combo pos-tracker"
KEEP="live-web acct-api-regr chan-orders-regr pos-tracker-regr tg-bot-regr tg-shadow-scan caddy"
echo "== BEFORE (unit enabled active)"
for u in $U; do echo "$u $(systemctl is-enabled $u.service 2>&1) $(systemctl is-active $u.service 2>&1)"; done
TM=$(systemctl list-unit-files --type=timer --no-legend 2>/dev/null | awk '{print $1}' | grep -E 'wfscan|classic|pos-tracker|swings|genetic|macd')
echo "timers: $TM"
for t in $TM; do $S systemctl disable --now $t 2>&1 | tail -1; done
for u in $U; do $S systemctl disable --now $u.service 2>&1 | tail -1; done
sleep 3
echo "== AFTER stopped units"
for u in $U; do echo "$u $(systemctl is-enabled $u.service 2>&1) $(systemctl is-active $u.service 2>&1)"; done
echo "== KEEP units"
for u in $KEEP; do echo "$u $(systemctl is-active $u.service 2>&1)"; done
echo "== listening project ports"
ss -ltn 2>/dev/null | awk '{print $4}' | grep -E ':(18[01][0-9]+|80[0-9][0-9])$' | sort
echo "== acct-api-regr /api/claude http: $(curl -s -o /dev/null -w '%{http_code}' --max-time 8 http://127.0.0.1:18102/api/claude)"
echo "== live-web 18110 http: $(curl -s -o /dev/null -w '%{http_code}' --max-time 8 http://127.0.0.1:18110/live/)"
echo "== load"; uptime
echo "== errors last 60s in keep units"
for u in chan-orders-regr pos-tracker-regr tg-bot-regr live-web acct-api-regr; do echo "$u $(journalctl -u $u.service --since '-60s' --no-pager 2>/dev/null | grep -c -i -E 'traceback|error')"; done
