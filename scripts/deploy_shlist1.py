import hashlib,shutil,subprocess,time,urllib.request,os,sys
tok=[l.split("=",1)[1].strip() for l in open("/etc/vps-github-bridge/token") if "=" in l][0]
dst="/opt/trading-bot/live/index.html"
if hashlib.md5(open(dst,"rb").read()).hexdigest()!='39f4b66ee3a3a58fb0c33a668748bf9e': print("DIVERGED"); sys.exit(1)
r=urllib.request.Request("https://api.github.com/repos/ruslan591/weather-_Odessa/contents/bot/live/index.html?ref=43a3ed74e11371e0fd841fe09a97e5aeb3ce1a9f",headers={"Authorization":"token "+tok,"Accept":"application/vnd.github.raw"})
new=urllib.request.urlopen(r,timeout=60).read()
bak="/opt/trading-bot/bak_shlist_"+time.strftime("%Y%m%d_%H%M%S"); os.makedirs(bak); shutil.copy2(dst,bak)
st=os.stat(dst); open(dst,"wb").write(new); os.chown(dst,st.st_uid,st.st_gid); os.chmod(dst,st.st_mode)
subprocess.run("systemctl restart live-web",shell=True); time.sleep(5)
print(subprocess.run("systemctl is-active live-web",shell=True,capture_output=True,text=True).stdout.strip(),hashlib.md5(new).hexdigest(),bak)
