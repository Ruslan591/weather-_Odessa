# weekend: stop remaining broker polling (fx_quotes, strategist); idempotent
import shutil, py_compile
def patch(p, old, new):
    s = open(p, encoding="utf-8").read()
    if new in s: print(p, "ALREADY"); return
    assert s.count(old) == 1, (p, old, s.count(old))
    shutil.copy2(p, p + ".bak_wk1226b"); open(p, "w", encoding="utf-8").write(s.replace(old, new)); py_compile.compile(p, doraise=True); print(p, "ok")
import re
Q = "/opt/trading-bot/fx/fx_quotes.py"; s = open(Q, encoding="utf-8").read()
if "WK1226b" not in s:
    m = re.findall(r"^( +)(while True:)\n", s, re.M); assert len(m) == 1, m
    ind = m[0][0]; head = ind + "while True:\n"
    patch(Q, head, head + ind + "    if fx_sched.closed_by_schedule(): time.sleep(60); continue    # WK1226b: rynok zakryt - brokera ne oprashivaem\n")
R = "/opt/trading-bot/strategist/runner.py"; s = open(R, encoding="utf-8").read()
if "WK1226b" not in s:
    i = s.index("def sync_broker("); j = s.index("\n", i) + 1; sig = s[i:j]
    patch(R, sig, sig + "    if broker_closed(): return    # WK1226b\n")
    patch(R, "    if rollover():\n        try: flatten(db)", "    if rollover() and not broker_closed():\n        try: flatten(db)")
    patch(R, "def fx_closed():\n", "def broker_closed():\n    \"\"\"Weekend/holiday by the fx schedule: do not call the broker at all.\"\"\"\n    import sys\n    if \"/opt/trading-bot/fx\" not in sys.path: sys.path.append(\"/opt/trading-bot/fx\")\n    import fx_sched\n    return fx_sched.closed_by_schedule()\n\n\ndef fx_closed():\n")
