#!/bin/bash
# deploy_shlive1: живой график тени (открытые/ждущие/условные тени двигаются в реальном времени) + текущий стоп тени с сервера. Идемпотентно, с откатом.
LV=/opt/trading-bot/live; VPY=/opt/trading-bot/venv/bin/python
TS=$(date +%Y%m%d_%H%M%S); B=/opt/trading-bot/bak_shlive_$TS; N=/tmp/shlivenew1; RAW=https://raw.githubusercontent.com/ruslan591/weather-_Odessa/main/scripts
rm -rf $N; mkdir -p $B $N; cp $LV/live_web.py $LV/index.html $B/; cp $LV/live_web.py $LV/index.html $N/
curl -s $RAW/patch_shlive.py -o $N/patch_shlive.py
OUT=$($VPY $N/patch_shlive.py $N 2>&1); echo "patch: $OUT"
case "$OUT" in ALREADY*) echo ALREADY_DONE; exit 0;; PATCHED*) ;; *) echo PATCH_FAIL; exit 1;; esac
$VPY -m py_compile $N/live_web.py || { echo COMPILE_FAIL; exit 1; }
if command -v node >/dev/null 2>&1; then
$VPY - <<'PY'
import re,subprocess
h=open("/tmp/shlivenew1/index.html",encoding="utf-8").read()
open("/tmp/shlivenew1/page.js","w",encoding="utf-8").write(max(re.findall(r"<script[^>]*>(.*?)</script>",h,re.S),key=len))
r=subprocess.run(["node","--check","/tmp/shlivenew1/page.js"],capture_output=True,text=True); print("node check rc",r.returncode,r.stderr[:300])
raise SystemExit(r.returncode)
PY
[ $? -eq 0 ] || { echo JS_SYNTAX_FAIL; exit 1; }
else echo "node absent, js syntax check skipped"; fi
cp $N/live_web.py $LV/live_web.py; cp $N/index.html $LV/index.html; chown tbot:tbot $LV/live_web.py $LV/index.html
rollback() { echo ROLLBACK; cp $B/live_web.py $B/index.html $LV/; chown tbot:tbot $LV/live_web.py $LV/index.html; systemctl restart live-web; sleep 8; echo ROLLED live=$(systemctl is-active live-web); exit 1; }
systemctl restart live-web; sleep 10
[ "$(systemctl is-active live-web)" = "active" ] || rollback
H=$(curl -s -m 5 http://127.0.0.1:18110/live/health); echo health=$H
[ "$H" = "ok" ] || rollback
(cd $LV && POS_DIR=/opt/trading-bot/positions_regr $VPY -c "
import live_web as L
o=L.build_shadow()
print('shadows',len(o),'live fields:',[(x.get('sn'),x['status'],x.get('cfs'),x.get('stop'),x.get('stop_now'),x.get('armed'),x.get('be')) for x in o if x['status'] in ('open','gate') or (x['status']=='filtered' and x.get('cfs') not in (None,'closed'))][:5])
") 2>&1 | tail -3
journalctl -u live-web --since "-1min" --no-pager | grep -i -E "error|traceback" | cut -c1-200 | tail -5
echo DEPLOYED $TS backup $B
