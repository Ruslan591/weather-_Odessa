set -e
R=https://raw.githubusercontent.com/ruslan591/weather-_Odessa/6e1338bccf7e6cceae46852c5bb28c8f4d0435c3/bot/strategist
D=/opt/trading-bot/strategist
V=/opt/trading-bot/venv/bin/python
T=/tmp/st_haiku
$V -c 'import PIL' 2>/dev/null || /opt/trading-bot/venv/bin/pip install -q Pillow
$V -c 'import PIL; print("PIL", PIL.__version__)'
if ! grep -q '^ANTHROPIC_API_KEY=' /etc/strategist/keys.env; then
  sed -n '/^ANTHROPIC_API_KEY=/p' /opt/weather-pipeline/repo/.env | head -1 | tr -d '"\r' >> /etc/strategist/keys.env
  echo key added
fi
rm -rf $T; mkdir -p $T
for f in haiku.py runner.py index.html; do curl -sf $R/$f -o $T/$f; done
cp $D/strategist.py $T/
$V -c "import sqlite3; a=sqlite3.connect('file:$D/journal.db?mode=ro', uri=True); b=sqlite3.connect('$T/j.db'); a.backup(b)"
chown -R tbot $T
cat > $T/test.py <<'PY'
import sys, sqlite3
sys.path.insert(0, "/tmp/st_haiku")
import strategist as S, haiku as HK
import runner as R
sys.path.insert(0, "/tmp/st_haiku")
db = R.init()
HK.analyze(R, db, "NEAR")
for r in db.execute("select status,side,order_type,entry,stop,take,note from signals where model like 'haiku%' order by id"): print("SIGNAL", r)
for r in db.execute("select sid,sym,side,typ,state,price,err from trades where prov='haiku'"): print("TRADE", r)
R.sync(db)
print("sync ok; spent", HK.spent(), "range", HK.flat_range("NEAR"))
PY
sudo -u tbot env STRAT_DB=$T/j.db PYTHONPATH=$T $V $T/test.py 2>&1 | tail -20
