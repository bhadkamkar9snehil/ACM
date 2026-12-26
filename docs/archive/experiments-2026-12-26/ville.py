"""Production EProcess on ideal iid healthy scores: share ever alarmed vs promised alpha; and delay after long health."""
import sys; sys.path.insert(0,'/home/user/ACM/src')
import numpy as np
from decision.eprocess import _EPS_GRID
rng=np.random.default_rng(0); a=0.4/52; thr=np.log(1/a)
def path(cal,x):
    cal=np.sort(cal); n=cal.size; g=n-np.searchsorted(cal,x,'right'); p=np.clip((g+rng.random(x.size))/(n+1),1e-12,1)
    return np.log(np.mean(_EPS_GRID[:,None]*p[None]**(_EPS_GRID[:,None]-1),0))
print('promised',round(a,4))
for n in(30,60,120,500):
    M=[np.maximum.accumulate(np.cumsum(path(rng.normal(size=n),rng.normal(size=5000)))) for _ in range(3000)]
    print('calib blocks',n,{T:round(float(np.mean([m[T-1]>=thr for m in M])),4) for T in(50,200,1000,5000)})
for n in(30,120,500):
  for H in(0,200,2000):
    D=[]
    for _ in range(300):
        cal=rng.normal(size=n); w0=np.cumsum(path(cal,rng.normal(size=H)))[-1] if H else 0
        for_ =w0+np.cumsum(path(cal,rng.normal(size=20000)+50)); h=np.flatnonzero(for_>=thr); D.append(h[0]+1 if h.size else 20000)
    print('50-sigma fault: calib',n,'healthy blocks before',H,'median delay (blocks)',np.median(D))
