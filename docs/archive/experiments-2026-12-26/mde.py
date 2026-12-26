"""Label-free yardstick: minimum detectable change (MDC) per channel from healthy data only,
then compare to what faults really do. MDC = t-quantile(budget, dof) * s."""
import sys,json; sys.path.insert(0,'/home/user/ACM/src')
import numpy as np
from scipy.special import stdtrit
from multiprocessing import get_context
from bench import cases as C
from bench.paired import _span
from oracle import twin
from sep import feats
MODELS=('linear','linear+mem','quad+mem','rff+mem','rff+mem,resid-of-linear')
def solve(A,Y,g):   # ridge, lambda by generalised cross-validation on the fit half (derived, not tuned)
    m=A.mean(0);sd=A.std(0);sd[sd==0]=1;B=(A-m)/sd;y0=Y.mean(0);w,U=np.linalg.eigh(B.T@B/len(B)); w=np.clip(w,0,None);c=U.T@(B.T@(Y-y0))/len(B)
    best=None
    for lam in 10.**np.arange(-7,2):
        W=U@(c/(w[:,None]+lam)); e=((Y-y0-B@W)**2).mean(0); df=(w/(w+lam)).sum()*g; q=e/(1-min(df/len(B),.99))**2
        best=[(q[i],W[:,i]) if best is None or q[i]<best[i][0] else best[i] for i in range(Y.shape[1])]
    W=np.stack([b[1] for b in best],1); return lambda A:(A-m)/sd@W+y0
def run(a):
    t,s,stage=a; n0=C.ONSET_AGES[stage]; D=C.DAY; ks=('machine-step','sensor-offset','new_state-level')
    cs={k:C.make_case(t,s,*k.split('-'),stage) for k in ks}; base=twin(cs[ks[0]]); d=base.shape[1]; nf=n0//2
    mu=base[:nf].mean(0);sd=base[:nf].std(0);sd[sd==0]=1; X={'healthy':base,**{k:c.x for k,c in cs.items()}}; out=[]
    F={k:feats(x[:n0+D],1,0,mu,sd) for k,x in X.items()}; rng=np.random.default_rng(0); step=max(1,nf//6000); idx=np.arange(0,nf,step)
    R={m:{k:np.zeros((n0+D,d)) for k in X} for m in MODELS}
    for j in range(d):
        S=[c for c in range(d) if c!=j]; L={k:f[1][:,S,0] for k,f in F.items()}; M={k:f[1][:,S].reshape(n0+D,-1) for k,f in F.items()}
        y=F['healthy'][0][idx,j:j+1]; sc=M['healthy'][idx].std(0);sc[sc==0]=1
        g=M['healthy'][idx][::max(1,len(idx)//400)]/sc; bw=np.sqrt(np.median(((g[:,None]-g[None])**2).sum(-1)))
        Om=rng.normal(size=(M['healthy'].shape[1],200))/bw/sc[:,None]; ph=rng.uniform(0,6.283,200)
        FX={'linear':lambda k:L[k],'linear+mem':lambda k:M[k],'quad+mem':lambda k:np.hstack([M[k],M[k]**2]),'rff+mem':lambda k:np.hstack([M[k],np.cos(M[k]@Om+ph)])}
        for m,fx in FX.items():
            h=solve(fx('healthy')[idx],y,1)
            for k in X: R[m][k][:,j]=F[k][0][:,j]-h(fx(k))[:,0]
        h=solve(M['healthy'][idx],y,1); r=y-h(M['healthy'][idx]); h2=solve(np.cos(M['healthy'][idx]@Om+ph),r,1)
        for k in X: R[MODELS[4]][k][:,j]=F[k][0][:,j]-h(M[k])[:,0]-h2(np.cos(M[k]@Om+ph))[:,0]
    for m in MODELS:
        hb=lambda r:np.median(r[:len(r)//60*60].reshape(-1,60,d),1)
        b=hb(R[m]['healthy'][nf:n0]); n=len(b); c=b.mean(0); s_=b.std(0,ddof=1); s_=np.where(s_>0,s_,np.inf); sp=_span(b); kap=np.maximum(3,(((b-c)/s_)**4).mean(0))
        nu=2*(n/sp)/(kap-1)-1; p=1/(365.25*24*d*2)/2; q=np.where(nu>=1,-stdtrit(np.maximum(nu,1),p),np.inf); mdc=q*s_*np.sqrt(1+sp/n)
        rec=dict(t=t,s=s,stage=stage,m=m,span=float(np.median(sp)),kap=float(np.median(kap)),nu=float(np.median(nu)),mdc=float(np.median(mdc)),sd=float(np.median(s_)))
        for k in X:
            e=np.abs(hb(R[m][k][n0:n0+D])-c)/mdc; rec[k]=float((e.max(1)>=1).mean())   # share of first-day hours above MDC on some channel
        out.append(rec)
    return out
if __name__=='__main__':
    J=[(t,s,st) for t in C.GENERATORS if C.GENERATORS[t][1]=='dev' for s in(8000,8001,8002) for st in('days','weeks','months')]
    with get_context('spawn').Pool(4) as p: R=[r for o in p.imap_unordered(run,J) for r in o]
    json.dump(R,open('mde.json','w'))
    for st in('days','weeks','months'):
        print(st)
        for m in MODELS:
            q=[r for r in R if r['m']==m and r['stage']==st]; f=lambda k,a=np.mean:a([r[k] for r in q])
            print(f"  {m:24s} span {f('span',np.median):5.1f}h kurt {f('kap',np.median):5.1f} dof {f('nu',np.median):6.1f} MDC {f('mdc',np.median):7.3f} sd-units | detected on day 1 (cases): step {sum(r['machine-step']>0 for r in q)}/{len(q)} offset {sum(r['sensor-offset']>0 for r in q)}/{len(q)} | NEW {sum(r['new_state-level']>0 for r in q)}/{len(q)} | healthy {sum(r['healthy']>0 for r in q)}/{len(q)}")
