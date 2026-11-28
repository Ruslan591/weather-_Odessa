import subprocess
def sh(c): print(subprocess.run(c,shell=True,capture_output=True,text=True).stdout)
sh("ls /opt/trading-bot/positions/ | head -60; grep -ln '_live1m_gate' /opt/trading-bot/positions/*.py /opt/trading-bot/*/*.py 2>/dev/null | grep -v bak")
sh("grep -n 'def _live1m_gate' -A40 /opt/trading-bot/positions/chan_orders.py | head -90")
