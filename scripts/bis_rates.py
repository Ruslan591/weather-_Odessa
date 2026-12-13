
import zipfile, csv, json, io
z=zipfile.ZipFile("/tmp/bis_cbpol.zip"); f=z.open(z.namelist()[0]); rd=csv.reader(io.TextIOWrapper(f,encoding="utf-8")); hdr=next(rd)
ix={h.split(":")[0]:i for i,h in enumerate(hdr)}
want={"US":"USD","XM":"EUR","GB":"GBP","JP":"JPY","AU":"AUD","CA":"CAD","CH":"CHF","NZ":"NZD"}
out={}; freqs=set(); areas=set()
for row in rd:
    a=row[ix["REF_AREA"]].split(":")[0]; fr=row[ix["FREQ"]].split(":")[0]
    areas.add(a); freqs.add(fr)
    if a in want and fr=="M":
        try: out.setdefault(want[a],{})[row[ix["TIME_PERIOD"]]]=float(row[ix["OBS_VALUE"]])
        except Exception: pass
print("freqs",freqs,"n areas",len(areas))
for c,d in out.items():
    k=sorted(d); print(c,len(k),k[0],d[k[0]],k[-1],d[k[-1]])
json.dump(out,open("/tmp/rates_bis.json","w"))
