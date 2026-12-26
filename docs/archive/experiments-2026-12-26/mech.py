import sys; sys.path.insert(0,'/home/user/ACM/src')
import numpy as np
from multiprocessing import get_context
from bench import cases as C
from online import OnlineMonitor
from oracle import twin
def run(t):
    c=C.make_case(t,6000,'machine','step','weeks'); x=c.x-twin(c)+np.random.default_rng(9).normal(size=c.x.shape)*c.noise_sd
    k=c.noise_sd>0; x=x[:,k]; m=OnlineMonitor([n for n,q in zip(c.columns,k) if q]); s=c.event.start; o=[]; ref=[]
    for i in range(0,s+4*C.DAY,60):
        n0=m.n_model; m.step(x[i:i+60]); h=(i+60-s)/60
        if m.n_model!=n0 and i>=s-3*C.DAY: ref.append(round(h,0))
        if h in(-1,1,6,12,24,36,48,72,96):
            w=m._independence()[0,:m.d]; o.append((h,round(float(w.min()),4),round(float(np.median(w)),3)))
    return t,'hours-after-onset,min weight,median weight',o,'refreshes',ref,'floor rank',1/65
if __name__=='__main__':
    with get_context('spawn').Pool(3) as p:
        for r in p.imap(run,['pump','motor','exchanger']): print(r)
