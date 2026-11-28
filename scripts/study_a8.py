import subprocess
def sh(c): print(subprocess.run(c,shell=True,capture_output=True,text=True).stdout)
sh("systemctl cat tg-bot-regr | grep -i 'ExecStart\\|WorkingDir\\|Environment'; systemctl cat tg-shadow-scan | grep -i 'ExecStart\\|WorkingDir\\|Environment'")
sh("grep -rln 'width_max' /opt --include=*.py 2>/dev/null | grep -v 'bak' | head")
