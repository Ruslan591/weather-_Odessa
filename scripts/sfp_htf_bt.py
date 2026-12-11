import json,os,sys,time,random,math,collections,urllib.request,datetime
PAIRS=['BTC','ETH','SOL','XRP','DOGE','ADA','BNB','LINK','AVAX','SUI','LTC','DOT']
DAYS=int(os.environ.get('DAYS','120')); SYNTH=os.environ.get('SYNTH')=='1'
M5=300000
def fetch(sym):
    fn='/tmp/sfp_%s_%d.json'%(sym,DAYS)
    if os.path.exists(fn) and not SYNTH: return json.load(open(fn))
    n=DAYS*288
    if SYNTH:
        rnd=random.Random(hash(sym)%1000); p=100.0; out=[]; t=1700000000000//M5*M5
        for i in range(n):
            o=p; c=o*(1+rnd.gauss(0,0.002)); h=max(o,c)*(1+abs(rnd.gauss(0,0.001))); l=min(o,c)*(1-abs(rnd.gauss(0,0.001)))
            v=rnd.uniform(50,150)*(3 if rnd.random()<0.03 else 1); tb=v*rnd.uniform(0.3,0.7)
            out.append([t,o,h,l,c,v,tb]); p=c; t+=M5
        return out
    end=int(time.time()*1000); rows=[]
    while len(rows)<n:
        u='https://data-api.binance.vision/api/v3/klines?symbol=%sUSDT&interval=5m&limit=1000&endTime=%d'%(sym,end)
        k=json.load(urllib.request.urlopen(u,timeout=30))
        if not k: break
        rows=[[x[0],float(x[1]),float(x[2]),float(x[3]),float(x[4]),float(x[5]),float(x[9])] for x in k]+rows
        end=k[0][0]-1; time.sleep(0.15)
    rows=rows[-n:]
    json.dump(rows,open(fn,'w')); return rows
def resample(R,tfmin):
    step=tfmin*60000; g=collections.OrderedDict()
    for r in R: g.setdefault(r[0]//step*step,[]).append(r)
    k=tfmin//5
    return [[t,v[0][1],max(x[2] for x in v),min(x[3] for x in v),v[-1][4],sum(x[5] for x in v),sum(x[6] for x in v)] for t,v in g.items() if len(v)==k]
VALID={60:72,240:240,1440:720}
def levels(R,tfmin):
    # swing highs/lows K=2 on resampled bars; returns list (conf_t, price, side)
    step=tfmin*60000; g=collections.OrderedDict()
    for r in R:
        k=r[0]//step*step; g.setdefault(k,[]).append(r)
    bars=[(k,max(x[2] for x in v),min(x[3] for x in v)) for k,v in g.items() if len(v)==tfmin//5]
    out=[]
    for i in range(2,len(bars)-2):
        k,h,l=bars[i]
        if h>max(bars[i-1][1],bars[i-2][1]) and h>max(bars[i+1][1],bars[i+2][1]): out.append((bars[i+2][0]+step,h,'H',tfmin))
        if l<min(bars[i-1][2],bars[i-2][2]) and l<min(bars[i+1][2],bars[i+2][2]): out.append((bars[i+2][0]+step,l,'L',tfmin))
    return out
def sess_id(t):
    d=t//86400000; m=(t%86400000)/60000.0
    return d*3+(0 if m<420 else (1 if m<810 else 2))
def poc(R,j,px):
    w=px*0.001; vol=collections.defaultdict(float)
    for r in R[max(0,j-LOOKB):j]:
        a=int(r[3]//w); b=int(r[2]//w); share=r[5]/(b-a+1)
        for q in range(a,b+1): vol[q]+=share
    q=max(vol,key=vol.get); return (q+0.5)*w
LOOKB=288
def sim(R,j,side,stop,tp,maxb=48):
    # returns (exit_price, reason)
    for q in range(j+1,min(len(R),j+1+maxb)):
        h,l=R[q][2],R[q][3]
        if side=='long':
            if l<=stop: return stop,'S'
            if h>=tp: return tp,'T'
        else:
            if h>=stop: return stop,'S'
            if l<=tp: return tp,'T'
    q=min(len(R)-1,j+maxb); return R[q][4],'X'
FEE_IN=0.0005; FEE={'S':0.0005,'T':0.0002,'X':0.0005}
def net_r(entry,exitp,side,stopd,why):
    g=((exitp-entry)/entry if side=='long' else (entry-exitp)/entry)
    return g/stopd,(g-FEE_IN-FEE[why])/stopd,(g-0.0002-(0.0002 if why=='T' else 0.0005))/stopd
def run(SIGTF,LVT):
    sigs=[]; data={}
    for s in PAIRS:
        try: R=fetch(s)
        except Exception as e: print('fetch fail',s,e); continue
        R5=R; R=resample(R5,SIGTF); data[s]=R
        T=[r[0] for r in R]; V=[r[5] for r in R]
        cvd=[];c=0
        for r in R: c+=2*r[6]-r[5]; cvd.append(c)
        vw=[];sid=None;pv=0;vv=0
        for r in R:
            k=sess_id(r[0])
            if k!=sid: sid=k;pv=0;vv=0
            pv+=(r[2]+r[3]+r[4])/3*r[5]; vv+=r[5]; vw.append(pv/vv if vv else r[4])
        lv=sorted(sum([levels(R5,x) for x in LVT],[])); li=0; act=[]; last=-99
        for j in range(30,len(R)-1):
            t=T[j]
            while li<len(lv) and lv[li][0]<=t: act.append(list(lv[li])); li+=1
            act=[a for a in act if t-a[0]<=VALID[a[3]]*3600000]
            H,L,C,O=R[j][2],R[j][3],R[j][4],R[j][1]
            cand=[];keep=[]
            for a in act:
                if a[2]=='H' and H>a[1]:
                    if C<a[1] and (H-a[1])/a[1]>=0.0003: cand.append(('short',a))
                elif a[2]=='L' and L<a[1]:
                    if C>a[1] and (a[1]-L)/a[1]>=0.0003: cand.append(('long',a))
                else: keep.append(a); continue
            act=keep
            if not cand or j-last<6: continue
            side,a=cand[0]
            if side=='short': stop=H*1.0003; sd=(stop-C)/C
            else: stop=L*0.9997; sd=(C-stop)/C
            if not (0.0015<=sd<=0.04): continue
            last=j
            volx=V[j]>=2*sum(V[j-20:j])/20
            if side=='short': cv=(H>=max(x[2] for x in R[j-12:j])) and cvd[j]<max(cvd[j-12:j])
            else: cv=(L<=min(x[3] for x in R[j-12:j])) and cvd[j]>min(cvd[j-12:j])
            conf=False
            if volx or True:
                pc=poc(R,j,C); conf=abs(a[1]-vw[j-1])/a[1]<=0.003 or abs(a[1]-pc)/a[1]<=0.003
            sigs.append(dict(sym=s,j=j,t=t,side=side,entry=C,stop=stop,sd=sd,vol=volx,cvd=cv,conf=conf,vwap=vw[j],tf=a[3]))
    return data,sigs
def stats(X):
    n=len(X)
    if not n: return 'n 0'
    w=sum(1 for x in X if x>0)/n; m=sum(X)/n; sdv=(sum((x-m)**2 for x in X)/n)**0.5
    return 'n %4d win %3.0f%% avgR %+.3f se %.3f sumR %+7.1f'%(n,100*w,m,sdv/n**0.5,sum(X))
def trade(R,sg,mode):
    side=sg['side'];e=sg['entry'];sd=sg['sd']
    if mode=='vwap':
        d=(sg['vwap']-e)/e if side=='long' else (e-sg['vwap'])/e
        if d<sd: return None
        tp=sg['vwap']
    else:
        tp=e*(1+mode*sd) if side=='long' else e*(1-mode*sd)
    xp,why=sim(R,sg['j'],side,sg['stop'],tp)
    return net_r(e,xp,side,sd,why)+(why,)
def main():
    global LOOKB
    SIGTF=int(sys.argv[1]); LVT=[int(x) for x in sys.argv[2].split(',')]; LOOKB=4320//SIGTF
    data,sigs=run(SIGTF,LVT)
    print('#### signal tf',SIGTF,'min; level tfs',LVT,'pairs',len(data),'days',DAYS,'signals',len(sigs),'by level tf',collections.Counter(s['tf'] for s in sigs))
    V={'A_sfp':lambda s:True,'B_sfp_vol':lambda s:s['vol'],'C_sfp_vol_cvd':lambda s:s['vol'] and s['cvd'],'D_sfp_vol_cvd_conf':lambda s:s['vol'] and s['cvd'] and s['conf']}
    rnd=random.Random(7)
    for name,f in V.items():
        S=[s for s in sigs if f(s)]
        print('\n==',name,'signals',len(S),'mean stop %.2f%%'%(100*sum(s['sd'] for s in S)/max(1,len(S))))
        for mode in (2,3,'vwap'):
            res=[]
            for s in S:
                r=trade(data[s['sym']],s,mode)
                if r: res.append((s['t'],s['sym'],r[0],r[1],r[2]))
            res.sort()
            if not res: print(' tp',mode,'n 0'); continue
            net=[x[3] for x in res]; gr=[x[2] for x in res]; h=len(res)//2
            mk=[x[4] for x in res]
            line=' tp %-4s NET %s | gross avg %+.3f | maker-est avg %+.3f | half1 %+.3f half2 %+.3f'%(mode,stats(net),sum(gr)/len(gr),sum(mk)/len(mk),sum(net[:h])/max(1,h),sum(net[h:])/max(1,len(net)-h))
            if mode!='vwap':
                ctl=[]
                for s in S:
                    R=data[s['sym']]
                    for _ in range(4):
                        j=rnd.randint(30,len(R)-60); sd2=rnd.choice(['long','short']); e=R[j][4]
                        stop=e*(1-s['sd']) if sd2=='long' else e*(1+s['sd'])
                        tp=e*(1+mode*s['sd']) if sd2=='long' else e*(1-mode*s['sd'])
                        xp,why=sim(R,j,sd2,stop,tp); ctl.append(net_r(e,xp,sd2,s['sd'],why)[1])
                line+='\n        CONTROL(random same stops) %s'%stats(ctl)
            print(line)
            if name in('A_sfp',) and mode==3:
                bp=collections.defaultdict(list)
                for x in res: bp[x[1]].append(x[3])
                print('        by pair sumR:',sorted(((k,len(v),round(sum(v),1)) for k,v in bp.items()),key=lambda z:z[2]))
                lt={}
                for x in res: pass
main()
