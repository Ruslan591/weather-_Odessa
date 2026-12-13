
import urllib.request, zipfile, io, csv
d=urllib.request.urlopen(urllib.request.Request("https://data.bis.org/static/bulk/WS_CBPOL_csv_flat.zip",headers={"User-Agent":"Mozilla/5.0"}),timeout=60).read()
open("/tmp/bis_cbpol.zip","wb").write(d)
z=zipfile.ZipFile(io.BytesIO(d)); print(z.namelist())
f=z.open(z.namelist()[0]); rd=csv.reader(io.TextIOWrapper(f,encoding="utf-8"))
hdr=next(rd); print(hdr[:14], len(hdr))
n=0
for row in rd:
    r=dict(zip(hdr,row))
    if r.get("REF_AREA") in ("US","XM","GB","JP","AU","CA","CH","NZ") and r.get("FREQ")=="M":
        n+=1
        if n<=8 or n%900==0: print({k:r[k] for k in hdr[:10]}, "..", row[-3:])
print("rows", n)
