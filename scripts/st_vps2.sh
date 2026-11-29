for u in classicbot classicbook genetic-panel macdtest-panel wfscan wfscan-panel swingsweb pos-tracker pos-tracker-afd pos-tracker-combo pos-tracker-regr acct-api-afd acct-api-combo; do
  echo "== $u"
  systemctl show $u.service -p ExecStart -p MainPID -p CPUUsageNSec -p MemoryCurrent -p Requires -p Wants -p WantedBy -p RequiredBy 2>/dev/null | sed 's/{ path=//; s/ ; argv.*//' | cut -c1-200
  echo "reverse deps: $(systemctl list-dependencies --reverse $u.service --no-pager 2>/dev/null | sed 1d | tr -d ' \n' | cut -c1-200)"
done
echo "== regr env of chan-orders and tg-bot"
systemctl cat chan-orders-regr.service 2>/dev/null | grep -E 'Environment|ExecStart|After|Requires|Wants' | cut -c1-220
systemctl cat pos-tracker-regr.service 2>/dev/null | grep -E 'Environment|ExecStart|After|Requires|Wants' | cut -c1-220
systemctl cat live-web.service 2>/dev/null | grep -E 'Environment|ExecStart|After|Requires|Wants' | cut -c1-220
echo "== who uses classic dir files"
grep -n "CLASSIC" /opt/trading-bot/positions/chan_orders.py | head -8 | cut -c1-200
echo "== cpu seconds per service"
for u in classicbot classicbook acct-api-regr chan-orders-regr tg-bot-regr tg-shadow-scan live-web wfscan-panel genetic-panel macdtest-panel swingsweb pos-tracker-regr; do echo "$u $(systemctl show $u.service -p CPUUsageNSec | cut -d= -f2)"; done | awk '{printf "%s %.0f s\n",$1,$2/1e9}'
nproc
