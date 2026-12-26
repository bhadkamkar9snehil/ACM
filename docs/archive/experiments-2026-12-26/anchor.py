"""Candidate evidence layer on bench.paired relations. Magnitude-aware: Student-t predictive tail.
dof = 2*Neff/(kurtosis-1) - 1 : Neff corrects serial dependence, kurtosis corrects heavy tails."""
import sys; sys.path.insert(0,'/home/user/ACM/src')
import numpy as np
from collections import deque
from scipy.special import stdtr
from bench.paired import _Relation,_scale
from constants import ALPHA_PER_ASSET_YEAR
class Rel(_Relation):
    def __init__(s,fit,ref,n):
        super().__init__(fit,ref,n)
        b=np.median(s.residual(ref).reshape(n,-1,fit.shape[1]),axis=1)
        s.m=b.mean(0); sd=b.std(0,ddof=1); s.s=np.where(sd>0,sd,np.inf)
        q=(b-s.m)/s.s; s.k=np.maximum(3,(q**4).mean(0)*(n/(n-1))**0)
class Ref:
    def __init__(self,h):
        n,r,d=h.shape; self.n=n//2; self.d=d; a,b=h.reshape(2,self.n*r,d)
        self.R=(Rel(a,b,self.n),Rel(b,a,self.n)); self.span=np.maximum(self.R[0].span,self.R[1].span)
        self.neff=self.n/self.span
        self.nu=[2*self.neff/(q.k-1)-1 for q in self.R]
        self.mean,sd=_scale(a); z=(a-self.mean)/sd; v,ax=np.linalg.eigh(z.T@z/len(a))
        P=ax[:,v>(1+np.sqrt(d/len(a)))**2]/sd[:,None]; H=h.mean(1)-self.mean
        # place seen by channel j: projection with j itself removed (j must not define its own place)
        self.P=[P]+[np.where(np.arange(d)[:,None]==j,0,P) for j in range(d)]
        self.seen=[H[:self.n]@p for p in self.P]
        self.rad=np.array([np.sqrt(((H[self.n:]@p)[:,None]-s[None])**2).sum(-1).min(1).max() if 0 else np.sqrt((((H[self.n:]@p)[:,None]-s[None])**2).sum(-1).min(1).max()) for p,s in zip(self.P,self.seen)])
    def known(self,block):
        c=block.mean(0)-self.mean
        return np.array([np.sqrt(((s-c@p)**2).sum(1).min()) for p,s in zip(self.P,self.seen)])<=self.rad
    def resid(self,block): return np.stack([np.median(r.residual(block),0) for r in self.R])
def pvals(ref,M,w):
    """M (halves,d): window means of w hourly residuals"""
    k=np.maximum(w/ref.span,1); out=[];sg=[]
    for r,nu,m in zip(ref.R,ref.nu,M):
        z=(m-r.m)/(r.s*np.sqrt(1/k+1/ref.neff)); p=np.where(nu>=1,2*stdtr(np.maximum(nu,1),-np.abs(z)),1.)
        out.append(np.where((m>r.high)|(m<r.low),p,1.)); sg.append(np.sign(z))
    return np.where(sg[0]==sg[1],np.maximum(*out),1.)
class Method:
    """gate: 'none' | 'all' (one place) | 'loo' (place without the judged channel)"""
    def __init__(self,gate): self.gate=gate; self.q=None
    def start(self,ref): self.ref=ref; self.S=np.zeros((0,2,ref.d)); self.lat=False; self.Q=[deque(maxlen=max(1,ref.n//2)) for _ in range(ref.d)]
    def update(self,res,known):
        if self.lat: return None
        d=self.ref.d; ok=np.ones(d,bool) if self.gate=='none' else np.full(d,known[0]) if self.gate=='all' else known[1:]
        for j in np.flatnonzero(ok): self.Q[j].append(res[:,j])
        if not ok.any(): return None
        A=[np.array(q) if q else np.zeros((0,2)) for q in self.Q]; best=(1,None); w=1;i=0
        while w<=self.ref.n//2 or w==1:
            i+=1; M=np.full((2,d),np.nan)
            for j in range(d):
                if ok[j] and len(A[j])>=w: M[:,j]=A[j][-w:].mean(0)
            p=np.nan_to_num(pvals(self.ref,M,w),nan=1.)*365.25*24*d*i*(i+1)
            j=int(p.argmin())
            if p[j]<=ALPHA_PER_ASSET_YEAR and p[j]<best[0]: best=(p[j],j)
            w*=2
        if best[1] is not None: self.lat=True
        return best[1]
