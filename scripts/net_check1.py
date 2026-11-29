import time, json, socket, ssl, urllib.request, statistics as st, subprocess
def get(u):
    t=time.time()
    try:
        r=urllib.request.urlopen(u,timeout=10); b=r.read(); return (time.time()-t)*1000, r.status, b
    except Exception as e:
        code=getattr(e,'code',None)
        return (time.time()-t)*1000, code or repr(e)[:60], b''
for name,u in (('fapi ping','https://fapi.binance.com/fapi/v1/ping'),('fapi time','https://fapi.binance.com/fapi/v1/time'),('spot api time','https://api.binance.com/api/v3/time'),('data-api time','https://data-api.binance.vision/api/v3/time')):
    ms=[]; codes=set(); offs=[]
    for i in range(8):
        a=time.time()*1000; t,c,b=get(u); z=time.time()*1000; codes.add(c); ms.append(t)
        if 'time' in u and c==200:
            try:
                s=json.loads(b)['serverTime']; offs.append(s-(a+z)/2)
            except Exception: pass
        time.sleep(0.2)
    print('%-14s codes %s rtt ms min %.0f median %.0f max %.0f%s' % (name, sorted(map(str,codes)), min(ms), st.median(ms), max(ms), (' | clock offset server-local median %.0f ms' % st.median(offs)) if offs else ''))
for host,port in (('fapi.binance.com',443),('fstream.binance.com',443),('stream.binance.com',9443),('data-stream.binance.vision',9443)):
    r=[]
    for i in range(4):
        t=time.time()
        try:
            s=socket.create_connection((host,port),timeout=8); r.append((time.time()-t)*1000); s.close()
        except Exception as e: r.append(-1)
        time.sleep(0.1)
    print('tcp connect %-28s ms %s' % (host+':'+str(port), ['%.0f'%x for x in r]))
def sh(c): return subprocess.run(c,shell=True,capture_output=True,text=True).stdout.strip()
print(sh("timedatectl 2>/dev/null | grep -i -E 'synchronized|NTP service|System clock'"))
print(sh("chronyc tracking 2>/dev/null | grep -i -E 'System time|Last offset|RMS'"))
