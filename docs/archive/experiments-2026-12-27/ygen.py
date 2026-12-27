import sys,os; sys.path.insert(0,'src')
import numpy as np; from multiprocessing import get_context
def one(a):
    t,seed,kind=a; from bench.cases import GENERATORS,DAY,WEAR_STEP,_pick_channel; from detector import Hours
    rng=np.random.default_rng([seed,sum(map(ord,t))]); n=375*DAY; on=365*DAY; w=np.zeros(n)
    if kind!='sensor': w[on:]=WEAR_STEP
    names,x,sd=GENERATORS[t][0](n,rng,w,np.zeros(n,bool)); f=np.random.default_rng([seed,7]); j=_pick_channel(names,x,f); s=max(sd[j],1e-9)
    if kind=='sensor': x[on:,j]+=8*s
    if kind=='swap': x[120*DAY:,j]+=8*s      # replaced sensor, then healthy; machine fault at day 365
    h=Hours.of_rows(x,60); np.savez(f'yr/{t}_{seed}_{kind}.npz',m=h.mean,c=h.cov.astype('f4'),i=h.index,j=j)
if __name__=='__main__':
    from bench.cases import GENERATORS
    J=[(t,s,k) for s in map(int,sys.argv[1:]) for t in GENERATORS for k in('machine','sensor','swap')]
    with get_context('spawn').Pool(4) as p: p.map(one,J,chunksize=1)
