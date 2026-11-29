#!/bin/bash
# deploy_ledmin1: виртуальный баланс теней: старт 20 $ (пересчёт с t0), ставка = минимум биржи по монете (+10%), рост ставок пропорционально балансу. Идемпотентно, с откатом.
LV=/opt/trading-bot/live; PS=/opt/trading-bot/positions; PR=/opt/trading-bot/positions_regr; VPY=/opt/trading-bot/venv/bin/python
TS=$(date +%Y%m%d_%H%M%S); B=/opt/trading-bot/bak_ledmin_$TS; N=/tmp/ledminnew1; RAW=https://raw.githubusercontent.com/ruslan591/weather-_Odessa/main/scripts
rm -rf $N; mkdir -p $B $N; cp $LV/live_web.py $LV/index.html $PS/shadow_ledger.py $PR/shadow_bal.json $B/; cp $LV/live_web.py $LV/index.html $N/
curl -s $RAW/shadow_ledger_min1.py -o $N/shadow_ledger.py; $VPY -m py_compile $N/shadow_ledger.py || { echo LEDGER_COMPILE_FAIL; exit 1; }
curl -s $RAW/patch_ledmin.py -o $N/patch_ledmin.py
OUT=$($VPY $N/patch_ledmin.py $N 2>&1); echo "patch: $OUT"
case "$OUT" in ALREADY*|PATCHED*) ;; *) echo PATCH_FAIL; exit 1;; esac
$VPY -m py_compile $N/live_web.py || { echo COMPILE_FAIL; exit 1; }
if command -v node >/dev/null 2>&1; then
$VPY - <<'PY'
import re,subprocess
h=open("/tmp/ledminnew1/index.html",encoding="utf-8").read()
open("/tmp/ledminnew1/page.js","w",encoding="utf-8").write(max(re.findall(r"<script[^>]*>(.*?)</script>",h,re.S),key=len))
r=subprocess.run(["node","--check","/tmp/ledminnew1/page.js"],capture_output=True,text=True); print("node check rc",r.returncode,r.stderr[:300]); raise SystemExit(r.returncode)
PY
[ $? -eq 0 ] || { echo JS_SYNTAX_FAIL; exit 1; }
fi
rollback() { echo ROLLBACK; cp $B/live_web.py $B/index.html $LV/; cp $B/shadow_ledger.py $PS/; cp $B/shadow_bal.json $PR/; chown tbot:tbot $LV/live_web.py $LV/index.html $PS/shadow_ledger.py $PR/shadow_bal.json; systemctl restart live-web; sleep 8; echo ROLLED live=$(systemctl is-active live-web); exit 1; }
cp $N/shadow_ledger.py $PS/shadow_ledger.py; cp $N/live_web.py $LV/live_web.py; cp $N/index.html $LV/index.html
$VPY - <<'PY'
import json
p="/opt/trading-bot/positions_regr/shadow_bal.json"; c=json.load(open(p))
if c.get("stake_mode") != "min":
    c["start_prev"] = c["start"]; c["start"] = 20.0; c["stake_mode"] = "min"; c["grow"] = True; c["min_buf"] = 1.1
    json.dump(c, open(p, "w"), ensure_ascii=False); print("cfg updated: start", c["start_prev"], "->", c["start"])
else: print("cfg already min mode, start", c["start"])
PY
chown tbot:tbot $LV/live_web.py $LV/index.html $PS/shadow_ledger.py $PR/shadow_bal.json
systemctl restart live-web; sleep 12
[ "$(systemctl is-active live-web)" = "active" ] || rollback
H=$(curl -s -m 5 http://127.0.0.1:18110/live/health); echo health=$H
[ "$H" = "ok" ] || rollback
journalctl -u live-web --since "-1min" --no-pager | grep -i -E "bal:|error|traceback" | cut -c1-200 | tail -5
ls -l /opt/trading-bot/live/data/fapi_filters.json 2>&1 | cut -c1-120
echo DEPLOYED $TS backup $B
