import subprocess,json
def sh(c): print(subprocess.run(c,shell=True,capture_output=True,text=True).stdout.encode("ascii","replace").decode())
sh("grep -n '_side_block' /opt/tg-notify/*.py | head; cat /opt/trading-bot/positions_regr/shadow_cfg.json; grep -n 'it\\[\"kind\"\\]\\|\"kind\":\\|kind=' /opt/tg-notify/tg_shadow.py | head -8")
