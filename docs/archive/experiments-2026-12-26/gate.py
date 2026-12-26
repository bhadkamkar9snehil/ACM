import sys,json,time; sys.path.insert(0,'/home/user/ACM/src')
import numpy as np
from collections import deque
from multiprocessing import get_context
from bench import cases as C
from bench.paired import PairedReference
from anchor import Ref,Method
V=['rank (paired)','t none','t place','t place-loo']
EV=[('machine','step'),('machine','ramp'),('sensor','offset'),('sensor','drift'),('new_state','level')]
def replay(x,V=V,cap=1024,rows=60):
    B=x[:len(x)//rows*rows].reshape(-1,rows,x.shape[1]); hits={v:[] for v in V}; ms={'t none':Method('none'),'t place':Method('all'),'t place-loo':Method('loo')}
    nxt=4; ref=None
    for i,b in enumerate(B):
        if i==nxt:
            h=B[max(0,i-cap):i]; ref=Ref(h); pr=PairedReference(h); [m.start(ref) for m in ms.values()]; nxt=i+min(i,cap)
        if ref is None: continue
        j=pr.update(b)
        if j is not None: hits[V[0]].append((i,j))
        r=ref.resid(b); k=ref.known(b)
        for v,m in ms.items():
            j=m.update(r,k)
            if j is not None: hits[v].append((i,j))
    return hits
def run(a):
    t,s,k,sh,st=a; c=C.make_case(t,s,k,sh,st) if k else C.make_case(t,s); on=c.event.start//60 if k else c.n//60; o=[]
    for v,h in replay(c.x).items():
        post=[q for q in h if q[0]>=on]
        o.append(dict(t=t,s=s,k=k or 'healthy',sh=sh,st=st,v=v,pre=sum(q[0]<on for q in h),yrs=on/24/365.25,det=bool(post),delay=post[0][0]-on+1 if post else None,chan=bool(post and k=='sensor' and c.columns[post[0][1]] in c.event.channels)))
    return o
def show(R):
    S=('hours','days','weeks','months')
    for v in V:
        q=[r for r in R if r['v']==v]; H=[r for r in q if r['k']=='healthy']
        f=lambda k,st:[r for r in q if r['k']==k and r['st']==st]
        g=lambda k:'/'.join(f"{sum(r['det'] for r in f(k,s))}" for s in S)+f" of {len(f(k,'weeks'))}"
        dl=[r['delay'] for r in q if r['k'] in('machine','sensor') and r['det']]
        print(f"{v:14s} healthy false {sum(r['pre'] for r in H)} in {sum(r['yrs'] for r in H):.1f}y | machine {g('machine')} | sensor {g('sensor')} (right ch {sum(r['chan'] for r in q)}) | NEW LEVEL misread {g('new_state')} | med delay {np.median(dl) if dl else None} h | {sum(r['pre'] for r in q if r['k']!='healthy')} stray pre-event")
if __name__=='__main__':
    a=sys.argv; types=a[1].split(','); J=[(t,s,k,sh,st) for t in types for s in range(int(a[2]),int(a[3])) for k,sh in EV for st in('hours','days','weeks','months')]+[(t,s,None,'','') for t in types for s in range(int(a[4]),int(a[5]))]
    R=[];t0=time.time()
    with get_context('spawn').Pool(4) as p, open(a[6],'w') as fo:
        for o in p.imap_unordered(run,J): R+=o; fo.write(json.dumps(o)+'\n'); fo.flush()
    show(R); print(len(J),'cases',round(time.time()-t0),'s')
