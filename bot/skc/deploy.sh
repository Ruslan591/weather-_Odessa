#!/bin/bash
# Выкладка SK Binance 30m (страница 18130) на VPS: bash deploy.sh [dry]
set -e
R=https://raw.githubusercontent.com/ruslan591/weather-_Odessa/main/bot/skc
B=/opt/trading-bot/skc
mkdir -p $B/data
for f in skc_engine.py skc_web.py index.html; do
  curl -fsS "$R/$f?cb=$(date +%s)" -o $B/$f.new && mv $B/$f.new $B/$f
done
cp /opt/trading-bot/fx/sk_strat.py $B/skc_strat.py
sed -i 's/^MIN_STOP_PIPS = 6.0/MIN_STOP_PIPS = 0.0/' $B/skc_strat.py
grep -n '^MIN_STOP_PIPS' $B/skc_strat.py
chown -R tbot:tbot $B
/opt/trading-bot/venv/bin/python -m py_compile $B/skc_engine.py $B/skc_web.py $B/skc_strat.py && echo COMPILED
cd $B && sudo -u tbot /opt/trading-bot/venv/bin/python -c "import skc_engine as e; print('import ok', e.TF, e.D)"
[ "$1" = "dry" ] && exit 0
cat > /etc/systemd/system/skc-engine.service <<'U'
[Unit]
Description=SK crypto engine 30m (paper, Binance data, page 18130)
After=network-online.target
[Service]
User=tbot
Environment=PYTHONUNBUFFERED=1
Environment=SKC_DIR=/opt/trading-bot/skc/data
WorkingDirectory=/opt/trading-bot/skc
ExecStart=/opt/trading-bot/venv/bin/python /opt/trading-bot/skc/skc_engine.py
Restart=always
RestartSec=10
Nice=12
CPUQuota=40%
MemoryMax=400M
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
ReadWritePaths=/opt/trading-bot/skc/data
[Install]
WantedBy=multi-user.target
U
cat > /etc/systemd/system/skc-web.service <<'U'
[Unit]
Description=SK crypto page 18130 (read only, localhost)
After=network-online.target skc-engine.service
[Service]
User=tbot
Environment=PYTHONUNBUFFERED=1
Environment=SKC_DIR=/opt/trading-bot/skc/data
Environment=SKC_PORT=18130
WorkingDirectory=/opt/trading-bot/skc
ExecStart=/opt/trading-bot/venv/bin/python /opt/trading-bot/skc/skc_web.py
Restart=always
RestartSec=5
Nice=10
CPUQuota=20%
MemoryMax=200M
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
[Install]
WantedBy=multi-user.target
U
systemctl daemon-reload
systemctl enable --now skc-engine.service skc-web.service
sleep 8
systemctl is-active skc-engine skc-web
journalctl -u skc-engine -n 8 --no-pager | tail -8
