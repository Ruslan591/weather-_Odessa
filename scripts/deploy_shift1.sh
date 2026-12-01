#!/bin/bash
# deploy_shift1: сервис tg-shadow-shift (повтор 1h/4h со сдвигом) + конфиг. Ничего боевого не трогает.
RAW=https://raw.githubusercontent.com/ruslan591/weather-_Odessa/main/scripts
PD=/opt/trading-bot/positions_regr
curl -s $RAW/shadow_shift.py -o /tmp/shadow_shift.py || exit 1
/opt/trading-bot/venv/bin/python -m py_compile /tmp/shadow_shift.py || { echo COMPILE_FAIL; exit 1; }
grep -q "def run_pass" /tmp/shadow_shift.py || { echo FILE_BAD; exit 1; }
install -o tbot -g tbot -m 644 /tmp/shadow_shift.py /opt/tg-notify/shadow_shift.py
[ -f $PD/shadow_shift.json ] || { echo '{"on": true, "tfs": ["1h", "4h"], "tp_f": 0.9, "be_f": 0.8}' > $PD/shadow_shift.json; chown tbot:tbot $PD/shadow_shift.json; }
cat > /etc/systemd/system/tg-shadow-shift.service <<'U'
[Unit]
Description=Shadow shift group 1h/4h (target and breakeven closer, replay on 1m candles)
After=network-online.target
[Service]
User=tbot
Environment=POS_DIR=/opt/trading-bot/positions_regr
Environment=PYTHONUNBUFFERED=1
WorkingDirectory=/opt/tg-notify
ExecStart=/opt/trading-bot/venv/bin/python /opt/tg-notify/shadow_shift.py
Restart=always
RestartSec=30
Nice=15
CPUQuota=50%
MemoryMax=800M
[Install]
WantedBy=multi-user.target
U
systemctl daemon-reload; systemctl enable --now tg-shadow-shift; sleep 20
systemctl is-active tg-shadow-shift
journalctl -u tg-shadow-shift --since "-1min" --no-pager | LC_ALL=C tr -cd '\11\12\40-\176' | tail -6
ls -la /opt/trading-bot/live/data | head -8; systemctl list-units --type=service --no-legend | grep -i "live\|shadow" | LC_ALL=C tr -cd '\11\12\40-\176'
echo DEPLOYED
