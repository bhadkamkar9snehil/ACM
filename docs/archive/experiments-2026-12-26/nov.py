"""Novelty x inconsistency table. Linear model, all thresholds = max of healthy holdout."""
import sys,json
sys.path.insert(0,'/home/user/ACM/src')
import numpy as np
from multiprocessing import get_context
from bench import cases as C
from oracle import twin
from sep import ridge
def run(a):
    t,seed,stage=a; n0=C.ONSET_AGES[stage]; D=C.DAY
    cs={k:C.make_case(t,seed,*k.split('-'),stage) for k in('machine-step','machine-ramp','sensor-offset','sensor-drift','new_state-level')}
    base=twin(cs['machine-step']); d=base.shape[1]; nf=int(n0*.6); out=[]
    mu=base[:nf].mean(0);sd=base[:nf].std(0);sd[sd==0]=1
    Z={'healthy':(base-mu)/sd,**{k:(c.x-mu)/sd for k,c in cs.items()}}; z=Z['healthy']
    lam,V=np.linalg.eigh(np.cov(z[:nf].T)); lam=lam[::-1];V=V[:,::-1]
    pick=[i for i in range(d) if lam[i]>1 and 1/(V[:,i]**4).sum()>=1.5] or [0]
    W=V[:,pick]/np.sqrt(lam[pick]); B=np.zeros((d,d));b0=np.zeros(d)
    for j in range(d):
        S=[c for c in range(d) if c!=j]; w,b=ridge(z[:nf][:,S],z[:nf,j]); B[j,S]=w;b0[j]=b
    hr=lambda r:r[:len(r)//60*60].reshape(-1,60,r.shape[1]).mean(1)
    M=hr(z[:nf]@W)
    dist=lambda q:np.sqrt(((hr(q@W)[:,None]-M[None])**2).sum(-1).min(1))
    res=lambda q:hr(q-q@B.T-b0)
    h=res(z[nf:n0]);m=h.mean(0);s=h.std(0);s[s==0]=np.inf
    inc=lambda q:np.abs((res(q)-m)/s).max(1)
    ti,tn=inc(z[nf:n0]).max(),dist(z[nf:n0]).max()
    for k,q in Z.items():
        w=q[n0:n0+D] if k in('healthy','machine-step','sensor-offset','new_state-level') else q[n0+4*D:]
        I=inc(w)>ti;N=dist(w)>tn
        out.append(dict(t=t,stage=stage,k=k,fam_ok=float((~N&~I).mean()),nov_ok=float((N&~I).mean()),fam_bad=float((~N&I).mean()),nov_bad=float((N&I).mean())))
    return out
if __name__=='__main__':
    jobs=[(t,s,st) for t in C.GENERATORS for s in range(7000,7008) for st in('days','weeks')]
    with get_context('spawn').Pool(2) as p: R=[r for o in p.imap_unordered(run,jobs) for r in o]
    json.dump(R,open('nov.json','w'))
    for st in('days','weeks'):
        print(st)
        for k in dict.fromkeys(r['k'] for r in R):
            q=[r for r in R if r['k']==k and r['stage']==st]
            print(f'{k:18s}',*[f"{c}={np.mean([r[c] for r in q]):.2f}" for c in('fam_ok','nov_ok','fam_bad','nov_bad')],' fam_bad by type',{t:round(float(np.mean([r['fam_bad'] for r in q if r['t']==t])),2) for t in C.GENERATORS})
