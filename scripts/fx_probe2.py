
import urllib.request, urllib.parse, re, io, zipfile, time
H={"User-Agent":"Mozilla/5.0"}
page="https://www.histdata.com/download-free-forex-historical-data/?/ascii/1-minute-bar-quotes/eurusd/2021"
try:
    html=urllib.request.urlopen(urllib.request.Request(page,headers=H),timeout=30).read().decode("utf8","ignore")
    tk=re.search(r'id="tk"[^>]*value="([^"]+)"',html) or re.search(r'name="tk"[^>]*value="([^"]+)"',html)
    print("page ok", len(html), "tk", tk.group(1) if tk else None)
    if tk:
        fields={"tk":tk.group(1),"date":"2021","datemonth":"2021","platform":"ASCII","timeframe":"M1","fxpair":"EURUSD"}
        req=urllib.request.Request("https://www.histdata.com/get.php",data=urllib.parse.urlencode(fields).encode(),headers=dict(H,Referer=page))
        t=time.time(); d=urllib.request.urlopen(req,timeout=120).read(); print("zip bytes",len(d),round(time.time()-t,1))
        z=zipfile.ZipFile(io.BytesIO(d)); print(z.namelist())
        f=z.namelist()[0]; print(z.open(f).read(300))
except Exception as e:
    print("histdata", repr(e)[:300])
