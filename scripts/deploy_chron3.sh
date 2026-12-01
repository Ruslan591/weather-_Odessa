#!/bin/bash
# deploy_chron3: хроника обычным шрифтом (без <pre>), перезапуск tg-chron, откат при ошибке.
TN=/opt/tg-notify; VPY=/opt/trading-bot/venv/bin/python; RAW=https://raw.githubusercontent.com/ruslan591/weather-_Odessa/main/scripts
TS=$(date +%Y%m%d_%H%M%S); N=/tmp/chronnew3; rm -rf $N; mkdir -p $N
cp $TN/tg_chron.py $TN/tg_chron.py.bak_$TS
curl -s $RAW/tg_chron_3.py -o $N/tg_chron.py
$VPY -m py_compile $N/tg_chron.py || { echo COMPILE_FAIL; exit 1; }
grep -q "u2003" $N/tg_chron.py || { echo FILE_BAD; exit 1; }
cp $N/tg_chron.py $TN/tg_chron.py; chown tbot:tbot $TN/tg_chron.py
systemctl restart tg-chron; sleep 15
if [ "$(systemctl is-active tg-chron)" != "active" ]; then cp $TN/tg_chron.py.bak_$TS $TN/tg_chron.py; systemctl restart tg-chron; echo ROLLBACK; exit 1; fi
journalctl -u tg-chron --since "-30s" --no-pager | LC_ALL=C tr -cd '\11\12\40-\176' | tail -5
echo DEPLOYED $TS
