"""Can an expectation model tell a new operating level from a fault? 14-day healthy prefix."""
import sys,json
sys.path.insert(0,'/home/user/ACM/src')
import numpy as np
from multiprocessing import get_context
from bench import cases as C
from oracle import twin
H=60
def feats(x,mem,sq,mu,sd):
    z=(x-mu)/sd; n,d=z.shape; G=[z]
    if mem:
        for tau in(8.,64.,512.):
            G.append(np.column_stack([C._lag(z[:,j],tau) for j in range(d)]))
    if sq: G=G+[g**2 for g in G]+[z**3]
    return z,np.stack(G,2) # n,d,copies
def ridge(A,y,lam=1e-6):
    m=A.mean(0);b0=y.mean();B=A-m
    w=np.linalg.solve(B.T@B+lam*len(A)*np.eye(A.shape[1])+1e-9*np.eye(A.shape[1]),B.T@(y-b0)); return w,b0-m@w
def flat(F,S,idx): return F[idx][:,S].reshape(len(idx),-1)
def select(F,y,j,env,d):
    """greedy channels minimising worst left-out-operating-range error"""
    S=[];best=np.inf
    while True:
        tr=[]
        for c in range(d):
            if c==j or c in S: continue
            e=[]
            for k in np.unique(env):
                a=np.flatnonzero(env!=k);b=np.flatnonzero(env==k); w,b0=ridge(flat(F,S+[c],a),y[a],1e-4)
                e.append(np.mean((y[b]-flat(F,S+[c],b)@w-b0)**2))
            tr.append((max(e),c))
        if not tr: break
        v,c=min(tr)
        if v>=best: break
        best=v;S.append(c)
    return S
def auc(p,q):
    p=np.asarray(p);q=np.asarray(q); return float((p[:,None]>q[None]).mean()+.5*(p[:,None]==q[None]).mean())
def run(a):
    t,seed=a; n0=C.ONSET_AGES['weeks']; out=[]
    cs={k:C.make_case(t,seed,*k.split('-'),'weeks') for k in('machine-step','machine-ramp','sensor-offset','new_state-level')}
    base=twin(cs['machine-step']); X={'healthy':base,**{k:c.x for k,c in cs.items()}}
    nf=int(n0*.6); mu=base[:nf].mean(0);sd=base[:nf].std(0);sd[sd==0]=1; d=base.shape[1]
    zz=(base[:nf]-mu)/sd; pc=zz@np.linalg.eigh(np.cov(zz.T))[1][:,-1]
    env=np.searchsorted(np.quantile(pc,[.2,.4,.6,.8]),pc)
    for name,mem,sq,inv in(('linear',0,0,0),('linear+memory',1,0,0),('nonlinear+memory',1,1,0),('invariant linear+memory',1,0,1),('invariant nonlinear+memory',1,1,1)):
        FF={k:feats(x,mem,sq,mu,sd) for k,x in X.items()}; z,F=FF['healthy']
        fit=np.arange(0,nf); sub=np.arange(0,nf,10); R={k:np.zeros((x.shape[0],d)) for k,x in X.items()}
        for j in range(d):
            S=[c for c in range(d) if c!=j]
            if inv: S=select(F[sub],z[sub,j],j,env[sub],d)
            w,b=ridge(flat(F,S,fit),z[fit,j],1e-6)
            for k,(zk,Fk) in FF.items(): R[k][:,j]=zk[:,j]-Fk[:,S].reshape(len(zk),-1)@w-b
        def hr(r): return r[:len(r)//H*H].reshape(-1,H,d).mean(1)
        ref=hr(R['healthy'][nf:n0]); s=ref.std(0); m=ref.mean(0); s[s==0]=np.inf
        sc=lambda r:np.abs((hr(r)-m)/s).max(1)
        win={k:sc(r[n0:n0+C.DAY] if k in('new_state-level','machine-step','sensor-offset') else r[n0+4*C.DAY:n0+5*C.DAY]) for k,r in R.items()}
        thr=sc(R['healthy'][nf:n0]).max()
        rec=dict(t=t,seed=seed,model=name,thr=float(thr))
        for k,v in win.items():
            rec[k]=dict(over=float((v>thr).mean()),med=float(np.median(v)),auc_vs_new=auc(v,win['new_state-level']))
        out.append(rec)
    return out
if __name__=='__main__':
    jobs=[(t,s) for t in C.GENERATORS for s in(6000,6001,6002,6003)]
    with get_context('spawn').Pool(4) as p, open('sep.jsonl','w') as f:
        for o in p.imap_unordered(run,jobs):
            for r in o: f.write(json.dumps(r)+'\n')
            f.flush()
