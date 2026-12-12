"""trend_4h_robust.py DAYS [synth] -- robustness of 4h Donchian trend + BTC SMA200d regime: long history, param grid, per-year, drawdown, control."""
import sys,os,json,time,datetime,urllib.request
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view as swv
DAYS=int(sys.argv[1]) if len(sys.argv)>1 else 3300
SYNTH='synth' in sys.argv[2:]
SYMS=[x+'USDT' for x in "BTC ETH BNB XRP ADA DOGE LTC LINK DOT TRX BCH ATOM ETC UNI AAVE AVAX SOL NEAR FIL HBAR".split()]
if SYNTH: SYMS=SYMS[:4]
BASES=["https://api.binance.com","https://data-api.binance.vision"]
COST=0.14; SMAN=1200
def klines0(sym,days):
    step=14400000; need=int(days*86400000/step)+1; end=None; parts=[]
    while need>0:
        lim=min(1000,need); d=None
        for b in BASES:
            u="%s/api/v3/klines?symbol=%s&interval=4h&limit=%d"%(b,sym,lim)+("&endTime=%d"%end if end else "")
            try: d=json.load(urllib.request.urlopen(u,timeout=20)); break
            except Exception: d=None
        if not d: break
        parts.insert(0,d); end=int(d[0][0])-1; need-=len(d)
        if len(d)<lim: break
    rows=[r for p in parts for r in p][:-1]
    return np.array([[float(x) for x in r[:6]] for r in rows])
def klines(sym,days):
    fn='/tmp/kl_%s_4h_%d.npy'%(sym,days)
    if os.path.exists(fn): return np.load(fn)
    r=klines0(sym,days); np.save(fn,r); return r
def synth(seed):
    rng=np.random.default_rng(seed); n=12000
    c=100*np.exp(np.cumsum(rng.normal(0.0001,0.012,n))); o=np.r_[c[0],c[:-1]]
    h=np.maximum(o,c)*(1+abs(rng.normal(0,0.004,n))); l=np.minimum(o,c)*(1-abs(rng.normal(0,0.004,n)))
    return np.c_[np.arange(n)*14400000+1.52e12,o,h,l,c,np.ones(n)]
def atr14(h,l,c,n=14):
    pc=np.r_[c[0],c[:-1]]; tr=np.maximum(h-l,np.maximum(abs(h-pc),abs(l-pc))); a=np.zeros_like(tr); a[:n]=tr[:n].mean()
    for i in range(n,len(tr)): a[i]=(a[i-1]*(n-1)+tr[i])/n
    return a
def trade(o,h,l,c,atr,ie,side,K):
    n=len(c); entry=o[ie]; risk=K*atr[ie-1]; stop=entry-side*risk; best=entry
    for k in range(ie,n):
        if (side>0 and l[k]<=stop) or (side<0 and h[k]>=stop):
            ex=(min(stop,o[k]) if side>0 else max(stop,o[k])) if k>ie else stop
            return side*(ex-entry)/entry*100-COST,risk/entry*100,k-ie
        best=max(best,c[k]) if side>0 else min(best,c[k])
        stop=max(stop,best-K*atr[k]) if side>0 else min(stop,best+K*atr[k])
    return side*(c[-1]-entry)/entry*100-COST,risk/entry*100,n-1-ie
def main():
    t0=time.time(); D={}
    for s in SYMS:
        a=synth(len(D)) if SYNTH else klines(s,DAYS)
        if len(a)>1500: D[s]=a
    b=D['BTCUSDT']; bc=b[:,4]; sma=np.full(len(bc),np.nan); cs=np.cumsum(np.r_[0,bc])
    for i in range(SMAN-1,len(bc)): sma[i]=(cs[i+1]-cs[i+1-SMAN])/SMAN
    bidx={int(t):i for i,t in enumerate(b[:,0])}
    print('pairs',len(D),{s:(len(a),datetime.datetime.utcfromtimestamp(a[0,0]/1000).strftime('%Y-%m')) for s,a in list(D.items())[:20]},'load %.0fs'%(time.time()-t0),flush=True)
    pre={}
    for s,a in D.items():
        t,o,h,l,c=a[:,0],a[:,1],a[:,2],a[:,3],a[:,4]
        regs=np.array([ (np.nan if bidx.get(int(x)) is None or np.isnan(sma[bidx[int(x)]]) else (1 if bc[bidx[int(x)]]>sma[bidx[int(x)]] else -1)) for x in t])
        pre[s]=(t,o,h,l,c,atr14(h,l,c),regs)
    rng=np.random.default_rng(5)
    grid=[(N,K,mode) for mode in ('long','both') for N in (10,20,40,55,100) for K in (2.0,3.0,4.0)]
    print('N K mode | trades avgR se | control avgR | diff | pairs+ | before2022 avgR | from2022 avgR',flush=True)
    base=None
    for N,K,mode in grid:
        real=[];ctl=[]
        for s,(t,o,h,l,c,atr,regs) in pre.items():
            n=len(c); hi=np.full(n,np.nan); lo=np.full(n,np.nan)
            if n>N+1:
                hi[N:]=swv(h,N).max(axis=1)[:n-N]; lo[N:]=swv(l,N).min(axis=1)[:n-N]
            busy=-1; dirs=[]
            for i in range(N,n-2):
                if i<=busy or np.isnan(regs[i]): continue
                side=0
                if c[i]>hi[i] and regs[i]>0: side=1
                elif mode=='both' and c[i]<lo[i] and regs[i]<0: side=-1
                if side==0: continue
                r,rp,held=trade(o,h,l,c,atr,i+1,side,K); busy=i+1+held
                real.append((t[i],t[min(n-1,i+1+held)],s,r/rp,r)); dirs.append(side)
            for sd in dirs:
                for _ in range(3):
                    ie=int(rng.integers(max(N,SMAN),n-2)); r,rp,held=trade(o,h,l,c,atr,ie,sd,K); ctl.append(r/rp)
        if not real: continue
        R=np.array([x[3] for x in real]); C=np.array(ctl)
        pp={}
        for x in real: pp.setdefault(x[2],[]).append(x[3])
        cut=datetime.datetime(2022,1,1).timestamp()*1000
        e=np.array([x[3] for x in real if x[0]<cut]); l2=np.array([x[3] for x in real if x[0]>=cut])
        se=R.std()/len(R)**0.5; sec=C.std()/len(C)**0.5
        print('%3d %.0f %-4s | %5d %+.3f %.3f | %+.3f | %+.3f (%.1f se) | %2d/%d | %+.3f (n%d) | %+.3f (n%d)'%(N,K,mode,len(R),R.mean(),se,C.mean(),R.mean()-C.mean(),(R.mean()-C.mean())/(se**2+sec**2)**0.5,sum(1 for v in pp.values() if sum(v)>0),len(pp),e.mean() if len(e) else 0,len(e),l2.mean() if len(l2) else 0,len(l2)),flush=True)
        if (N,K,mode) in ((20,3.0,'long'),(20,3.0,'both'),(55,3.0,'both')):
            real.sort(key=lambda x:x[1])
            cum=np.cumsum([x[3] for x in real]); peak=np.maximum.accumulate(cum); dd=(cum-peak).min()
            yr={}
            for x in real: yr.setdefault(datetime.datetime.utcfromtimestamp(x[0]/1000).year,[]).append(x[3])
            print('    year avgR (n):',{y:(round(float(np.mean(v)),3),len(v)) for y,v in sorted(yr.items())})
            ls=0;cur=0
            for x in real:
                cur=cur+1 if x[3]<0 else 0; ls=max(ls,cur)
            mo={}
            for x in real: mo.setdefault(datetime.datetime.utcfromtimestamp(x[1]/1000).strftime('%Y-%m'),0.0); mo[datetime.datetime.utcfromtimestamp(x[1]/1000).strftime('%Y-%m')]+=x[3]
            mv=np.array(list(mo.values()))
            print('    sumR %+.0f, max drawdown of cumulative R %.0f, longest loss streak %d trades, months %d, losing months %d, worst month %+.1f R, best %+.1f R'%(cum[-1],dd,ls,len(mv),(mv<0).sum(),mv.min(),mv.max()))
    print('DONE %.0fs'%(time.time()-t0))
main()
