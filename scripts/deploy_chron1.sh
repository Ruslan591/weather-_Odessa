#!/bin/bash
# deploy_chron1: tl_log + обёртка pos.step (метки времени бота) и сервис tg-chron (хроника позиций и теней линии 4 в Telegram). С откатом.
PS=/opt/trading-bot/positions; TN=/opt/tg-notify; VPY=/opt/trading-bot/venv/bin/python; RAW=https://raw.githubusercontent.com/ruslan591/weather-_Odessa/main/scripts
TS=$(date +%Y%m%d_%H%M%S); B=/opt/trading-bot/bak_chron_$TS; N=/tmp/chronnew1; rm -rf $N; mkdir -p $B $N
cp $PS/pos.py $B/pos.py; [ -f $TN/tg_chron.py ] && cp $TN/tg_chron.py $B/
curl -s $RAW/tl_log_2.py -o $N/tl_log.py; curl -s $RAW/tg_chron_2.py -o $N/tg_chron.py; curl -s $RAW/patch_tllog.py -o $N/patch_tllog.py; curl -s $RAW/chron_test_wrap.py -o $N/chron_test_wrap.py
$VPY -m py_compile $N/tl_log.py $N/tg_chron.py || { echo COMPILE_FAIL; exit 1; }
echo "env keys:"; grep -o "^TG_[A-Z_]*" /opt/trading-bot/tg.env | tr '\n' ' '; echo
cp $PS/pos.py $N/pos.py; cp $N/tl_log.py $N/pos_dir_tl_log.py
OUT=$($VPY $N/patch_tllog.py $N/pos.py 2>&1); echo "patch: $OUT"
case "$OUT" in ALREADY*|PATCHED*) ;; *) echo PATCH_FAIL; exit 1;; esac
# тест обёртки во временной копии каталога (боевые файлы не тронуты)
T=/tmp/chron_pos_test; rm -rf $T; mkdir -p $T; cp $PS/*.py $T/; cp $N/pos.py $T/pos.py; cp $N/tl_log.py $T/tl_log.py
sed "s#/opt/trading-bot/positions'#/tmp/chron_pos_test'#" $N/chron_test_wrap.py > $T/_t.py
(cd $T && POS_DIR=/opt/trading-bot/positions_regr $VPY _t.py 2>&1 | tail -3) | tee /tmp/chron_wrap_out.txt
grep -q "exit match True t_out match True" /tmp/chron_wrap_out.txt || { echo WRAP_TEST_FAIL; exit 1; }
# dry-run на открытой сделке линии 4
KEY=$($VPY - <<'PY'
import json
o=json.load(open("/opt/trading-bot/live/data/bal_lines.json")); r=[x for x in o["lines"]["l2"]["tl"] if x[8] is None]
print("S"+str(r[0][0]) if r else "")
PY
)
echo "open key: $KEY"
if [ -n "$KEY" ]; then (cd $N && POS_DIR=/opt/trading-bot/positions_regr PYTHONPATH=$N $VPY tg_chron.py dry $KEY 2>&1 | head -40) | tee /tmp/chron_open_dry.txt; grep -q "Traceback" /tmp/chron_open_dry.txt && { echo OPEN_DRY_FAIL; exit 1; }; fi
# установка
rollback() { echo ROLLBACK; cp $B/pos.py $PS/pos.py; chown tbot:tbot $PS/pos.py; rm -f $PS/tl_log.py; systemctl disable --now tg-chron >/dev/null 2>&1; systemctl restart pos-tracker-regr tg-shadow-scan; sleep 6; echo ROLLED pos=$(systemctl is-active pos-tracker-regr) shadow=$(systemctl is-active tg-shadow-scan); exit 1; }
cp $N/tl_log.py $PS/tl_log.py; cp $N/pos.py $PS/pos.py; cp $N/tg_chron.py $TN/tg_chron.py; chown tbot:tbot $PS/tl_log.py $PS/pos.py $TN/tg_chron.py
cat > /etc/systemd/system/tg-chron.service <<'UNIT'
[Unit]
Description=Telegram chronicle of positions and shadows (line 4)
After=network-online.target
[Service]
User=tbot
Environment=POS_DIR=/opt/trading-bot/positions_regr
Environment=PYTHONUNBUFFERED=1
WorkingDirectory=/opt/tg-notify
ExecStart=/opt/trading-bot/venv/bin/python /opt/tg-notify/tg_chron.py
Restart=always
RestartSec=10
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl restart pos-tracker-regr tg-shadow-scan; sleep 8
[ "$(systemctl is-active pos-tracker-regr)" = "active" ] && [ "$(systemctl is-active tg-shadow-scan)" = "active" ] || rollback
systemctl enable --now tg-chron; sleep 25
echo "tg-chron: $(systemctl is-active tg-chron)"; journalctl -u tg-chron --since "-40s" --no-pager | cut -c1-220 | tail -8
journalctl -u pos-tracker-regr -u tg-shadow-scan --since "-40s" --no-pager | grep -i -E "tl_log|traceback|error" | cut -c1-200 | tail -4
echo DEPLOYED $TS backup $B
