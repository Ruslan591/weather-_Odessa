set -e
B=https://raw.githubusercontent.com/ruslan591/weather-_Odessa/main
cd /opt/trading-bot/fx
curl -sf $B/bot/fx/sk_exec.py -o sk_exec.py.new && python3 -m py_compile sk_exec.py.new && mv sk_exec.py.new sk_exec.py && chown tbot:tbot sk_exec.py
systemctl stop sk-engine-fx
curl -sf $B/scripts/fx_reset_sk.py | python3 -
systemctl start sk-engine-fx
curl -sf $B/scripts/fx_patch_sk5.py | python3 -
sed -e 's#sk_engine.py#sk_exec.py#g' -e 's#sk-engine-fx#sk-exec-fx#g' /etc/systemd/system/sk-engine-fx.service > /etc/systemd/system/sk-exec-fx.service
grep -n 'ExecStart\|Description' /etc/systemd/system/sk-exec-fx.service
systemctl daemon-reload; systemctl enable --now sk-exec-fx; systemctl restart live-web-fx
sleep 25
systemctl is-active sk-engine-fx sk-exec-fx live-web-fx
journalctl -u sk-exec-fx --since '-1min' --no-pager | tail -8
ls -la /opt/trading-bot/positions_fx/sk_exec_view.json && cat /opt/trading-bot/positions_fx/sk_exec_view.json | head -c 900
