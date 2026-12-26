import subprocess,socket,time
ips={x[4][0] for x in socket.getaddrinfo("api.stockstrader.com",443,socket.AF_INET)}
seen={}; end=time.time()+220
while time.time()<end:
    for l in subprocess.run(["ss","-tnpH"],capture_output=True,text=True).stdout.splitlines():
        f=l.split()
        if len(f)>5 and f[4].rsplit(":",1)[0] in ips:
            k=(f[3],f[4]); 
            if k not in seen:
                pid=f[5].split("pid=")[1].split(",")[0]; seen[k]=1
                print(time.strftime("%H:%M:%S",time.gmtime()),open("/proc/%s/cmdline"%pid,"rb").read().replace(b"\0",b" ").decode()[-70:],flush=True)
    time.sleep(0.1)
print("TOTAL",len(seen))
