#!/bin/bash
# deploy_ledskip1: исключения монет (skip_syms), старт 10 $, риск сделки в строках журнала линий; live-web пишет live/data/bal_lines.json для хроники. С откатом.
LV=/opt/trading-bot/live; PS=/opt/trading-bot/positions; PR=/opt/trading-bot/positions_regr; VPY=/opt/trading-bot/venv/bin/python
TS=$(date +%Y%m%d_%H%M%S); B=/opt/trading-bot/bak_ledskip_$TS; N=/tmp/ledskipnew1; RAW=https://raw.githubusercontent.com/ruslan591/weather-_Odessa/main/scripts
rm -rf $N; mkdir -p $B $N; cp $LV/live_web.py $PS/shadow_ledger.py $PR/shadow_bal.json $B/; cp $LV/live_web.py $N/
curl -s $RAW/shadow_ledger_min3.py -o $N/shadow_ledger.py; $VPY -m py_compile $N/shadow_ledger.py || { echo LEDGER_COMPILE_FAIL; exit 1; }
curl -s $RAW/patch_balfile.py -o $N/patch_balfile.py
OUT=$($VPY $N/patch_balfile.py $N 2>&1); echo "patch: $OUT"
case "$OUT" in ALREADY*|PATCHED*) ;; *) echo PATCH_FAIL; exit 1;; esac
$VPY -m py_compile $N/live_web.py || { echo COMPILE_FAIL; exit 1; }
rollback() { echo ROLLBACK; cp $B/live_web.py $LV/; cp $B/shadow_ledger.py $PS/; cp $B/shadow_bal.json $PR/; chown tbot:tbot $LV/live_web.py $PS/shadow_ledger.py $PR/shadow_bal.json; systemctl restart live-web; sleep 8; echo ROLLED live=$(systemctl is-active live-web); exit 1; }
cp $N/shadow_ledger.py $PS/shadow_ledger.py; cp $N/live_web.py $LV/live_web.py
$VPY - <<'PY'
import json
p="/opt/trading-bot/positions_regr/shadow_bal.json"; c=json.load(open(p))
c["start"] = 10.0; c["skip_syms"] = ["BTC", "LINK", "LTC"]
json.dump(c, open(p, "w"), ensure_ascii=False); print("cfg: start 10.0, skip_syms", c["skip_syms"])
PY
chown tbot:tbot $LV/live_web.py $PS/shadow_ledger.py $PR/shadow_bal.json
systemctl restart live-web; sleep 14
[ "$(systemctl is-active live-web)" = "active" ] || rollback
H=$(curl -s -m 5 http://127.0.0.1:18110/live/health); echo health=$H
[ "$H" = "ok" ] || rollback
$VPY - <<'PY'
import json, os
p="/opt/trading-bot/live/data/bal_lines.json"
if os.path.exists(p):
    o=json.load(open(p)); print("bal_lines.json ok: start", o["start"], "skip", o.get("skip_syms"), {k: len(v["ids"]) for k, v in o["lines"].items()})
else: print("bal_lines.json NOT written")
PY
journalctl -u live-web --since "-1min" --no-pager | grep -i -E "bal:|bal_lines|error|traceback" | cut -c1-200 | tail -5
echo DEPLOYED $TS backup $B
