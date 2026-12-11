"""trend_4h_bt.py DAYS [synth] -- Donchian breakout trend following on 4h, BTC>SMA200d regime filter, chandelier trail 3 ATR.
Control: same exit rule, random entry bars, same direction. Fees 0.05%/side + 0.02%/side slippage."""
import sys,os,json,time,urllib.request
import numpy as np
DAYS=int(sys.argv[1]) if len(sys.argv)>1 else 1000
SYNTH='synth' in sys.argv[2:]
SYMS=[x+'USDT' for x in "BTC ETH BNB SOL XRP DOGE ADA AVAX LINK DOT LTC TRX BCH ATOM NEAR UNI AAVE SUI APT ARB OP INJ HBAR FIL ETC".split()]
if SYNTH: SYMS=SYMS[:4]
BASES=["https://api.binance.com","https://data-api.binance.vision"]
COST=0.14   # round trip, percent
KATR=3.0; SMAN=1200
def klines0(sym,tf,days):
    step={"4h":14400000}[tf]; need=int(days*86400000/step)+1; end=None; parts=[]
    while need>0:
        lim=min(1000,need); d=None
        for b in BASES:
            u="%s/api/v3/klines?symbol=%s&interval=%s&limit=%d"%(b,sym,tf,lim)+("&endTime=%d"%end if end else "")
            try: d=json.load(urllib.request.urlopen(u,timeout=20)); break
            except Exception: d=None
        if not d: break
        parts.insert(0,d); end=int(d[0][0])-1; need-=len(d)
        if len(d)<lim: break
    rows=[r for p in parts for r in p][:-1]
    return np.array([[float(x) for x in r[:6]] for r in rows])
def klines(sym,tf,days):
    fn='/tmp/kl_%s_%s_%d.npy'%(sym,tf,days)
    if os.path.exists(fn): return np.load(fn)
    r=klines0(sym,tf,days); np.save(fn,r); return r
def synth(seed):
    rng=np.random.default_rng(seed); n=6000
    c=100*np.exp(np.cumsum(rng.normal(0.0002,0.012,n))); o=np.r_[c[0],c[:-1]]
    h=np.maximum(o,c)*(1+abs(rng.normal(0,0.004,n))); l=np.minimum(o,c)*(1-abs(rng.normal(0,0.004,n)))
    return np.c_[np.arange(n)*14400000+1.6e12,o,h,l,c,np.ones(n)]
def atr14(h,l,c,n=14):
    pc=np.r_[c[0],c[:-1]]; tr=np.maximum(h-l,np.maximum(abs(h-pc),abs(l-pc))); a=np.zeros_like(tr); a[:n]=tr[:n].mean()
    for i in range(n,len(tr)): a[i]=(a[i-1]*(n-1)+tr[i])/n
    return a
def trade(o,h,l,c,atr,ie,side):
    n=len(c); entry=o[ie]; risk=KATR*atr[ie-1]; stop=entry-side*risk; best=entry
    for k in range(ie,n):
        if (side>0 and l[k]<=stop) or (side<0 and h[k]>=stop):
            ex=(min(stop,o[k]) if side>0 else max(stop,o[k])) if k>ie else stop
            return side*(ex-entry)/entry*100-COST,risk/entry*100,k-ie
        best=max(best,c[k]) if side>0 else min(best,c[k])
        stop=max(stop,best-KATR*atr[k]) if side>0 else min(stop,best+KATR*atr[k])
    return side*(c[-1]-entry)/entry*100-COST,risk/entry*100,n-1-ie
def main():
    t0=time.time(); D={}
    for s in SYMS:
        a=synth(len(D)) if SYNTH else klines(s,'4h',DAYS)
        if len(a)>200: D[s]=a
    print('pairs',len(D),{s:len(a) for s,a in list(D.items())[:5]},'time %.0fs'%(time.time()-t0),flush=True)
    b=D['BTCUSDT']; bc=b[:,4]; sma=np.full(len(bc),np.nan)
    cs=np.cumsum(np.r_[0,bc]); 
    for i in range(SMAN-1,len(bc)): sma[i]=(cs[i+1]-cs[i+1-SMAN])/SMAN
    bidx={int(t):i for i,t in enumerate(b[:,0])}
    rng=np.random.default_rng(11)
    V=[('N20_long_btcfilter',20,'long',True),('N55_long_btcfilter',55,'long',True),('N20_long_nofilter',20,'long',False),('N55_long_nofilter',55,'long',False),('N20_both_btcregime',20,'both',True),('N55_both_btcregime',55,'both',True)]
    for name,N,mode,filt in V:
        real=[];ctl=[];per={}
        for s,a in D.items():
            t,o,h,l,c=a[:,0],a[:,1],a[:,2],a[:,3],a[:,4]; n=len(c); atr=atr14(h,l,c)
            busy=-1; dirs=[]
            for i in range(N,n-2):
                if i<=busy: continue
                j=bidx.get(int(t[i]))
                if j is None or np.isnan(sma[j]): continue
                reg=1 if bc[j]>sma[j] else -1
                hi=h[i-N:i].max(); lo=l[i-N:i].min(); side=0
                if c[i]>hi and (reg>0 or not filt) : side=1
                elif mode=='both' and c[i]<lo and (reg<0 or not filt): side=-1
                if side==0: continue
                r,rp,held=trade(o,h,l,c,atr,i+1,side); busy=i+1+held
                real.append((t[i],s,r,r/rp,held)); dirs.append(side)
            lo_i=max(N,SMAN) if filt else N
            for sd in dirs:
                for _ in range(5):
                    ie=int(rng.integers(lo_i,n-2)); r,rp,held=trade(o,h,l,c,atr,ie,sd); ctl.append((r,r/rp))
        if not real: print(name,'no trades'); continue
        real.sort(); R=np.array([x[2] for x in real]); RR=np.array([x[3] for x in real]); C=np.array([x[0] for x in ctl]); CR=np.array([x[1] for x in ctl])
        span=(max(x[0] for x in real)-min(x[0] for x in real))/86400000/30.4; h2=len(real)//2
        pp={}
        for x in real: pp.setdefault(x[1],[]).append(x[3])
        top=sorted(((k,len(v),round(sum(v),1)) for k,v in pp.items()),key=lambda z:-z[2])
        print('\n==',name,'trades',len(real),'(%.1f per month, %.1f per pair-month)'%(len(real)/span,len(real)/span/len(D)),'avg hold %.1f bars'%np.mean([x[4] for x in real]))
        print('  REAL    win %4.1f%% avg net %+.3f%% avgR %+.3f (se %.3f) sumR %+.1f'%(100*(R>0).mean(),R.mean(),RR.mean(),RR.std()/len(RR)**0.5,RR.sum()))
        print('  CONTROL win %4.1f%% avg net %+.3f%% avgR %+.3f (se %.3f)'%(100*(C>0).mean(),C.mean(),CR.mean(),CR.std()/len(CR)**0.5))
        print('  halves avgR: %+.3f | %+.3f'%(RR[:h2].mean(),RR[h2:].mean()),' top pairs (n,sumR):',top[:3],' worst:',top[-2:],' pairs positive %d of %d'%(sum(1 for z in top if z[2]>0),len(top)))
        rg=[x for x in real if True]
    print('DONE %.0fs'%(time.time()-t0))
main()
