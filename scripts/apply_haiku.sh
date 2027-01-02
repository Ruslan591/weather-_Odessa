set -e
D=/opt/trading-bot/strategist
V=/opt/trading-bot/venv/bin/python
T=/tmp/st_haiku
$V - <<'PY'
import sqlite3, time, sys
db = sqlite3.connect("file:/opt/trading-bot/strategist/journal.db?mode=ro", uri=True)
r = db.execute("select v from meta where k='slot'").fetchone()
if not r or r[0] != str(int(time.time() - 780) // 14400):
    print("CYCLE RUNNING, not applied"); sys.exit(1)
PY
for f in runner.py index.html; do cp -p $D/$f $D/$f.bak_haiku0102; done
for f in haiku.py runner.py index.html; do cp $T/$f $D/$f; chmod 644 $D/$f; done
systemctl restart strategist strategist-web
sleep 110
systemctl is-active strategist strategist-web
journalctl -u strategist --since '-2 min' -o cat | grep -E 'haiku|Traceback|Error|error' | tail -25
