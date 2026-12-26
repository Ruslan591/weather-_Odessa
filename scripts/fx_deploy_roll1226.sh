set -e
cd /opt/trading-bot/fx
for f in fx_sched.py fx_exec.py sk_exec.py sk_engine.py fx_chan.py; do curl -sf https://raw.githubusercontent.com/ruslan591/weather-_Odessa/c422441df4e94850a7fe12e4ad26a704a7b5b628/bot/fx/$f -o /tmp/new_$f; /opt/trading-bot/venv/bin/python -c "import py_compile;py_compile.compile('/tmp/new_$f',cfile='/tmp/c.pyc',doraise=True)"; done
for f in fx_sched.py fx_exec.py sk_exec.py sk_engine.py fx_chan.py; do cp -p $f $f.bak_roll1226; cat /tmp/new_$f > $f; done
systemctl restart sk-exec-fx fx-exec sk-engine-fx chan-orders-fx
sleep 25
systemctl is-active sk-exec-fx fx-exec sk-engine-fx chan-orders-fx fx-quotes strategist
journalctl -u sk-exec-fx -u fx-exec -u sk-engine-fx -u chan-orders-fx --since "-24s" --no-pager | grep -iE "error|Traceback|Error" | head
echo LOGCHECK_DONE
