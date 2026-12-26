"""Perfect-expectation test: feed OnlineMonitor (fault case - healthy twin) + sensor noise."""
import sys,json
sys.path.insert(0,'/home/user/ACM/src')
import numpy as np
from multiprocessing import get_context
from bench import cases as C
from online import OnlineMonitor
def twin(case):
    gen,_=C.GENERATORS[case.asset_type]
    rng=np.random.default_rng([case.seed,sum(map(ord,case.asset_type))])
    return gen(case.n,rng,np.zeros(case.n),np.zeros(case.n,bool))[1]
def run(a):
    t,seed,kind,shape,stage,mode=a
    if kind=='healthy':
        c=C.make_case(t,seed,healthy_rows=30*C.DAY); start=c.n
    else:
        c=C.make_case(t,seed,kind,shape,stage); start=c.event.start
    x=c.x
    if mode=='oracle':
        nz=np.random.default_rng([seed,99]).normal(size=x.shape)*c.noise_sd
        x=x-twin(c)+nz
    keep=[j for j in range(x.shape[1]) if c.noise_sd[j]>0] if mode=='oracle' else list(range(x.shape[1]))
    x=x[:,keep]; m=OnlineMonitor([c.columns[j] for j in keep],60.)
    pre=[];post=[]
    for s in range(0,c.n,60):
        for ad in m.step(x[s:s+60]): (post if ad.row>=start else pre).append((ad.kind,ad.row-start))
    ind=float(np.median(m._independence()[0,:m.d]))
    f=[r for k,r in post if k in('machine','sensor')]; u=[r for k,r in post if k in('machine','sensor','unresolved','new_state')]
    return dict(t=t,seed=seed,kind=kind,shape=shape,stage=stage,mode=mode,fault=f[0]/60 if f else None,any=u[0]/60 if u else None,pre=[k for k,_ in pre],ind=ind)
if __name__=='__main__':
    jobs=[(t,s,k,sh,st,m) for t in C.GENERATORS for s in(6000,) for m in('real','oracle')
      for k,sh,st in [('healthy','','')]+[(k,sh,st) for k,sh in(('machine','step'),('machine','ramp'),('sensor','offset'),('sensor','drift')) for st in('days','weeks')]]
    with get_context('spawn').Pool(4) as p, open('oracle.jsonl','w') as f:
        for r in p.imap_unordered(run,jobs): f.write(json.dumps(r)+'\n'); f.flush()
