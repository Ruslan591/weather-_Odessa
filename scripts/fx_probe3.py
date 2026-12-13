
import urllib.request, io
IDS={"USD":"IR3TIB01USM156N","EUR":"IR3TIB01EZM156N","GBP":"IR3TIB01GBM156N","JPY":"IR3TIB01JPM156N","AUD":"IR3TIB01AUM156N","CAD":"IR3TIB01CAM156N","CHF":"IR3TIB01CHM156N","NZD":"IR3TIB01NZM156N"}
for c,i in IDS.items():
    try:
        d=urllib.request.urlopen(urllib.request.Request("https://fred.stlouisfed.org/graph/fredgraph.csv?id="+i,headers={"User-Agent":"Mozilla/5.0"}),timeout=30).read().decode()
        L=[l for l in d.strip().split("\n")[1:] if l.split(",")[1] not in (".","")]
        print(c,i,len(L),"first",L[0],"last",L[-1])
    except Exception as e:
        print(c,i,"ERR",repr(e)[:100])
