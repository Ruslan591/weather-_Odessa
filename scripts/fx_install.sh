#!/bin/bash
# fx_install.sh <commit_sha> [start]: раскладывает файлы форекс-счёта на VPS (боевые каталоги positions/live/classic не трогает).
# Каталоги: /opt/trading-bot/fx (код, копия боевых .py + fx_*), /opt/trading-bot/fx_live (страница), /opt/trading-bot/positions_fx (данные счёта).
set -e
SHA=$1; R=https://raw.githubusercontent.com/ruslan591/weather-_Odessa/$SHA/bot/fx
F=/opt/trading-bot/fx; L=/opt/trading-bot/fx_live; D=/opt/trading-bot/positions_fx
mkdir -p $F $L $D
for f in market.py fx_boot.py fx_chan.py fx_acct.py fx_quotes.py fx_cmp.py fx_exec.py; do curl -sf -m 25 --retry 4 --retry-delay 3 "$R/$f" -o $F/$f; done
curl -sf -m 25 --retry 4 --retry-delay 3 "$R/fx_live.py" -o $L/fx_live.py
python3 - <<'PY'
s = open("/opt/trading-bot/live/index.html", encoding="utf-8").read()
for a, b in (("a>=1?p.toFixed(4)", "a>=1?p.toFixed(5)"), ('id="btc">BTC', 'id="btc">EURUSD'), ("'BTC '+(b?fp(b)", "'EURUSD '+(b?fp(b)")):
    assert s.count(a) == 1, a
    s = s.replace(a, b)
assert s.count('BTC 1m') >= 1
s = s.replace('BTC 1m', '1m пары')     # подписи проверки живой свечи: на форексе проверяется 1m свеча самой пары (по умолчанию в chan_orders source=pair)
open("/opt/trading-bot/fx_live/index.html", "w", encoding="utf-8").write(s)
import json, os
f = "/opt/trading-bot/positions_fx/exit_cfg.json"
if not os.path.exists(f):
    c = json.load(open("/opt/trading-bot/positions_regr/exit_cfg.json"))
    c["be"]["lock_unit"] = "r"; c["be"]["lock_val"] = 0.7      # у крипты замок 0.5% цены при типичном риске 0.6-0.8% -> у форекса в долях риска
    json.dump(c, open(f, "w"), indent=1)
print("files ok")
PY
[ -f /opt/trading-bot/live/token.txt ] && [ ! -f $L/token.txt ] && cp /opt/trading-bot/live/token.txt $L/token.txt && chmod 600 $L/token.txt
chown -R tbot:tbot $F $L $D
PY=/opt/trading-bot/venv/bin/python
ENVC="Environment=POS_DIR=$D
Environment=CHAN_SRC=regr
Environment=CHAN_EDGE=1
Environment=KL_CACHE_DIR=/tmp/klcache_fx
Environment=CLASSIC_DIR=$F
Environment=FX_START=10
Environment=FX_LEV=500
Environment=FX_STAKE=1075
Environment=FX_LIQ=0.9
Environment=CHAN_SLOT_EQ=3.4"
cat > /etc/systemd/system/chan-orders-fx.service <<UNIT
[Unit]
Description=Chan orders FX (paper, regression channel on forex)
After=network-online.target
[Service]
User=tbot
$ENVC
WorkingDirectory=$F
ExecStart=$PY $F/fx_chan.py
Restart=always
RestartSec=10
Nice=10
[Install]
WantedBy=multi-user.target
UNIT
cat > /etc/systemd/system/acct-api-fx.service <<UNIT
[Unit]
Description=Account API FX
After=network-online.target
[Service]
User=tbot
$ENVC
Environment=ACCT_PORT=18122
WorkingDirectory=$F
ExecStart=$PY $F/fx_acct.py
Restart=always
RestartSec=10
Nice=10
[Install]
WantedBy=multi-user.target
UNIT
cat > /etc/systemd/system/live-web-fx.service <<UNIT
[Unit]
Description=Live web FX (read 18120, control 18121, localhost only)
After=network-online.target acct-api-fx.service
[Service]
User=tbot
Environment=POS_DIR=$D
Environment=LIVE_PORT=18120
Environment=LIVE_CTL_PORT=18121
Environment=ACCT_PORT=18122
Environment=FX_DIR=$F
Environment=FX_START=10
Environment=FX_LEV=500
Environment=FX_STAKE=1075
Environment=FX_LIQ=0.9
Environment=CHAN_SLOT_EQ=3.4
WorkingDirectory=$L
ExecStart=$PY $L/fx_live.py
Restart=always
RestartSec=10
Nice=10
CPUQuota=25%
MemoryMax=300M
[Install]
WantedBy=multi-user.target
UNIT
cat > /etc/systemd/system/fx-quotes.service <<UNIT
[Unit]
Description=FX quotes recorder (R StocksTrader bid/ask -> 1m bars)
After=network-online.target
[Service]
User=tbot
Environment=FX_QDB=$D/quotes.db
Environment=FX_ACC=92233851
WorkingDirectory=$F
ExecStart=$PY $F/fx_quotes.py
Restart=always
RestartSec=10
Nice=10
[Install]
WantedBy=multi-user.target
UNIT
cat > /etc/systemd/system/fx-exec.service <<UNIT
[Unit]
Description=FX executor (paper -> R StocksTrader demo), mode via FX_EXEC_MODE
After=network-online.target
[Service]
User=tbot
Environment=POS_DIR=$D
Environment=FX_ACC=92233851
Environment=FX_EXEC_MODE=dry
WorkingDirectory=$F
ExecStart=$PY $F/fx_exec.py
Restart=always
RestartSec=15
Nice=10
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable fx-exec >/dev/null 2>&1
systemctl enable --now fx-quotes
echo installed
if [ "$2" = "start" ]; then
  systemctl enable --now chan-orders-fx acct-api-fx live-web-fx
  sleep 20
  for s in chan-orders-fx acct-api-fx live-web-fx; do echo "$s: $(systemctl is-active $s)"; done
fi
