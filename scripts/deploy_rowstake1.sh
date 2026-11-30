#!/bin/bash
# deploy_rowstake1: в строках «Старше окна списка» и в строках списка внутри линии сумма в $ считается по ставке сделки из журнала линии (а не по фиксированным 6 $). Только index.html, с откатом.
LV=/opt/trading-bot/live; VPY=/opt/trading-bot/venv/bin/python
TS=$(date +%Y%m%d_%H%M%S); B=/opt/trading-bot/bak_rowstake_$TS; N=/tmp/rowstakenew1; RAW=https://raw.githubusercontent.com/ruslan591/weather-_Odessa/main/scripts
rm -rf $N; mkdir -p $B $N; cp $LV/index.html $B/; cp $LV/index.html $N/
curl -s $RAW/patch_rowstake.py -o $N/patch_rowstake.py
OUT=$($VPY $N/patch_rowstake.py $N 2>&1); echo "patch: $OUT"
case "$OUT" in ALREADY*) echo ALREADY_DONE; exit 0;; PATCHED*) ;; *) echo PATCH_FAIL; exit 1;; esac
if command -v node >/dev/null 2>&1; then
$VPY - <<'PY'
import re,subprocess
h=open("/tmp/rowstakenew1/index.html",encoding="utf-8").read()
open("/tmp/rowstakenew1/page.js","w",encoding="utf-8").write(max(re.findall(r"<script[^>]*>(.*?)</script>",h,re.S),key=len))
r=subprocess.run(["node","--check","/tmp/rowstakenew1/page.js"],capture_output=True,text=True); print("node check rc",r.returncode,r.stderr[:300]); raise SystemExit(r.returncode)
PY
[ $? -eq 0 ] || { echo JS_SYNTAX_FAIL; exit 1; }
fi
cp $N/index.html $LV/index.html; chown tbot:tbot $LV/index.html
systemctl restart live-web; sleep 10
[ "$(systemctl is-active live-web)" = "active" ] && [ "$(curl -s -m 5 http://127.0.0.1:18110/live/health)" = "ok" ] || { echo ROLLBACK; cp $B/index.html $LV/; chown tbot:tbot $LV/index.html; systemctl restart live-web; sleep 8; echo ROLLED live=$(systemctl is-active live-web); exit 1; }
echo health=ok; echo DEPLOYED $TS backup $B
