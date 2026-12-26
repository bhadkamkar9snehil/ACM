"""Prototype of the proposed core. One epoch = one frozen reference; life doubles between epochs.
fit half -> expectation (model picked per channel by smallest MDC on ref half) ; ref half -> centre, scale, span, dof.
Evidence = t predictive tail over windows 1,2,4.. hours, only from familiar hours."""
import sys,json,time; sys.path.insert(0,'/home/user/ACM/src')
import numpy as np
from scipy.special import stdtr,stdtrit
from multiprocessing import get_context
from bench import cases as C
from bench.paired import _span
from sep import feats
BY=365.25*24; V=['no gate','knn','knn+lev','knn, linear only','knn+lev, no range']
def fitm(A,y):
    m=A.mean(0);sd=A.std(0);sd[sd==0]=1;B=(A-m)/sd;y0=y.mean();G=B.T@B/len(B);w,U=np.linalg.eigh(G);w=np.clip(w,0,None);c=U.T@(B.T@(y-y0))/len(B);best=None
    for lam in 10.**np.arange(-7,2):
        W=U@(c/(w+lam));e=((y-y0-B@W)**2).mean();q=e/(1-min((w/(w+lam)).sum()/len(B),.99))**2
        if best is None or q<best[0]: best=(q,W,lam)
    _,W,lam=best; Q=U/np.sqrt(w+lam)
    return lambda A:((A-m)/sd@W+y0,(((A-m)/sd@Q)**2).sum(1))
def hour(r): return np.median(r[:len(r)//60*60].reshape(-1,60,*r.shape[1:]),1)
def replay(x,cap=1024,rec=None):
    H=len(x)//60; x=x[:H*60]; d=x.shape[1]; hits={v:[] for v in V}; e0=24
    mu0=x[:60*4].mean(0); s0=x[:60*4].std(0); s0[s0==0]=1; _,FA=feats(x,1,0,mu0,s0) # causal memory features
    while e0<H:
        a=max(0,e0-cap)*60; b=e0*60; e1=min(H,e0+min(e0,cap)); mid=(a+b)//2; n=(b-mid)//60; mid=b-n*60
        st=max(1,(mid-a)//6000); idx=np.arange(a,mid,st); sl=slice(mid,e1*60)
        res={}; lev={}
        for mode in('lin','mix'):
            Rj=np.zeros(((e1*60-mid)//60,d));Lj=np.zeros_like(Rj);best=np.full(d,np.inf)
            for m in(('linear',) if mode=='lin' else('linear','mem','quad')):
                for j in range(d):
                    S=[c for c in range(d) if c!=j]
                    fx=(lambda F:F[:,S,0]) if m=='linear' else (lambda F:F[:,S].reshape(len(F),-1)) if m=='mem' else (lambda F:np.hstack([F[:,S].reshape(len(F),-1),F[:,S].reshape(len(F),-1)**2]))
                    if fx(FA[:1]).shape[1]*2>len(idx): continue
                    y=FA[idx,j,0]
                    if y.std()==0: continue
                    p,l=fitm(fx(FA[idx]),y)(fx(FA[sl])); h=hour(FA[sl][:,j,0]-p); md=mdc(h[:n],d)[0]
                    if md<best[j] or m=='linear': best[j]=md; Rj[:,j]=h; Lj[:,j]=l.reshape(-1,60).mean(1)
            res[mode]=Rj; lev[mode]=Lj
        # place: directions shared by several channels, hourly mean, distance to fit-half life
        X=FA[a:e1*60,:,0].reshape(-1,60,d).mean(1); nfh=(mid-a)//60; z=FA[idx][:,:,0]; m=z.mean(0);sd=z.std(0);sd[sd==0]=1
        w,U=np.linalg.eigh(((z-m)/sd).T@((z-m)/sd)/len(z)); P=U[:,w>(1+np.sqrt(d/len(z)))**2]
        c=(X-m)/sd@P; sn=c[:nfh]; D=np.concatenate([np.sqrt(((q[:,None]-sn[None])**2).sum(-1).min(1)) for q in np.array_split(c[nfh:],8) if len(q)])
        fam=D[n:]<=D[:n].max()
        for v in V:
            mode='lin' if 'linear only' in v else 'mix'; R,L=res[mode],lev[mode]; ref,live=R[:n],R[n:]
            ok=np.ones(live.shape,bool) if v=='no gate' else np.repeat(fam[:,None],d,1)
            if 'lev' in v: ok&=L[n:]<=L[:n].max(0)
            h=detect(ref,live,ok,'no range' not in v)
            if h: hits[v].append((e0+h[0],h[1]))
        e0=e1
    return hits
def stats(ref):
    n=len(ref); c=ref.mean(0); s=ref.std(0,ddof=1); s=np.where(s>1e-12,s,np.inf); sp=_span(ref); k=np.maximum(3,(((ref-c)/s)**4).mean(0)); return n,c,s,sp,2*(n/sp)/(k-1)-1
def mdc(h,d):
    n,c,s,sp,nu=stats(h[:,None]); return np.where(nu>=1,-stdtrit(np.maximum(nu,1),.5/(BY*d*2)),1e6)*s*np.sqrt(1+sp/n)
def detect(ref,live,ok,rng):
    n,c,s,sp,nu=stats(ref); lo,hi=ref.min(0),ref.max(0); d=ref.shape[1]; best=None
    for j in range(d):
        if nu[j]<1: continue
        t=np.flatnonzero(ok[:,j]); r=live[t,j]; cs=np.r_[0,np.cumsum(r)]; w=1;i=0
        while w<=max(1,n//2) and w<=len(r):
            i+=1; m=(cs[w:]-cs[:-w])/w; z=(m-c[j])/(s[j]*np.sqrt(1/max(w/sp[j],1)+sp[j]/n)); p=2*stdtr(nu[j],-np.abs(z))*BY*d*i*(i+1)
            if rng: p=np.where((m>hi[j])|(m<lo[j]),p,9)
            h=np.flatnonzero(p<=1)
            if h.size and (best is None or t[h[0]+w-1]<best[0]): best=(int(t[h[0]+w-1]),j)
            w*=2
    return best
import gate; gate.V=V; gate.replay=replay
def run(a):
    gate.V=V; gate.replay=replay; return gate.run(a)
if __name__=='__main__':
    a=sys.argv; types=a[1].split(','); J=[(t,s,k,sh,st) for t in types for s in range(int(a[2]),int(a[3])) for k,sh in gate.EV for st in('hours','days','weeks','months')]+[(t,s,None,'','') for t in types for s in range(int(a[4]),int(a[5]))]
    R=[];t0=time.time()
    with get_context('spawn').Pool(4) as p, open(a[6],'w') as fo:
        for o in p.imap_unordered(run,J): R+=o; fo.write(json.dumps(o)+'\n'); fo.flush()
    gate.show(R); print(len(J),'cases',round(time.time()-t0),'s')
