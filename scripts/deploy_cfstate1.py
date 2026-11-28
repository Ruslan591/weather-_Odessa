import hashlib,shutil,subprocess,time,urllib.request,os,sys,py_compile
COM={'bot/live/index.html': 'cd461819671de8ffcdab7b8c0a4c9e287f17c36d', 'bot/live/live_web.py': '20192c5799ed335fdeb45e1b195daf63b6cb0c54'}; T=[('bot/live/index.html', '/opt/trading-bot/live/index.html', 'ae73796dbf9bcc52c183f8063054922e'), ('bot/live/live_web.py', '/opt/trading-bot/live/live_web.py', '3789ca4d5b915e6efcbdd2263bbd9d7d')]
tok=[l.split("=",1)[1].strip() for l in open("/etc/vps-github-bridge/token") if "=" in l][0]
def get(p,ref):
    r=urllib.request.Request("https://api.github.com/repos/ruslan591/weather-_Odessa/contents/%s?ref=%s"%(p,ref),headers={"Authorization":"token "+tok,"Accept":"application/vnd.github.raw"})
    return urllib.request.urlopen(r,timeout=60).read()
bak="/opt/trading-bot/bak_cfstate_"+time.strftime("%Y%m%d_%H%M%S"); os.makedirs(bak); new={}
for g,dst,md in T:
    if hashlib.md5(open(dst,"rb").read()).hexdigest()!=md: print("DIVERGED",dst); sys.exit(1)
    new[dst]=get(g,COM[g]); shutil.copy2(dst,bak)
def restore():
    for g,dst,md in T: shutil.copy2(os.path.join(bak,os.path.basename(dst)),dst)
for g,dst,md in T:
    st=os.stat(dst); open(dst,"wb").write(new[dst]); os.chown(dst,st.st_uid,st.st_gid); os.chmod(dst,st.st_mode)
try: py_compile.compile("/opt/trading-bot/live/live_web.py",doraise=True)
except Exception as e: print("COMPILE FAIL",e); restore(); sys.exit(1)
subprocess.run("systemctl restart live-web",shell=True); time.sleep(6)
a=subprocess.run("systemctl is-active live-web",shell=True,capture_output=True,text=True).stdout.strip(); print("live-web",a,bak)
if a!="active": restore(); subprocess.run("systemctl restart live-web",shell=True); print("ROLLED BACK")
