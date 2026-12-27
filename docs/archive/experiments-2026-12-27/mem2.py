import sys,glob,time,collections; sys.path.insert(0,'src')
import numpy as np, detector as D
from multiprocessing import get_context
def consistent(define,life,rows):
    """longest recent stretch whose older part the newer part explains"""
    n=len(life); k=24
    while 2*k<=n or k<n:
        older=life[max(0,n-2*k):n-k]; k2=n-max(0,n-2*k)
        # reversed time: walking back from the recent half
        ref=define(life[n-(k//2*2):],rows); back=older[::-1]
        kinds={D.FAULT,D.OPERATION}
        if any(e.finding.kind in kinds for e in D.episodes(ref,back)[0]): break
        k=k2
    return life[n-k:]
class W(D.Watch):
    mode='cap'
    def step(self,new):
        self.life=new[:0] if self.life is None else self.life; self.live=new if self.live is None else self.live+new; out=[]
        while True:
            seen,strange=(D.episodes(self.ref,self.live) if self.ref and len(self.live) else ([],np.zeros(self.live.mean.shape,bool)))
            stop,learn,moved=self._refresh_at(seen,strange); end=len(self.live) if stop is None else stop+1
            out+=[e.finding for e in D.report(seen) if self.told<=e.claimed<end]; self.told=end
            if stop is None: return out
            c=self.live[:end][learn]; self.life=(c if moved else self.life+c)[-self.cap:]
            if self.mode=='test' or (self.mode in('testR','testRP') and self.define is D.Relations): self.life=consistent(self.define,self.life,self.rows)
            self.life=self.life[len(self.life)%2:]; self.live=self.live[end:]; self.told=0; self.ref=self.define(self.life,self.rows); self.next_at=2*len(self.life); self.log.append((int(self.live.index[0]) if len(self.live) else -1,len(self.life)))
V={'512':(512,'cap'),'1024':(1024,'cap'),'2048':(2048,'cap'),'all':(10**9,'cap'),'test':(10**9,'test'),'testR':(10**9,'testR'),'allP':(10**9,'P'),'testRP':(10**9,'testRP'),'1024P':(1024,'P'),'512P':(512,'P'),'2048P':(2048,'P')}
def make(v,rows): return D.Detector(rows,24,float(v[1:]))
def one(a):
    f,v=a; z=np.load(f); t0=time.time(); H=D.Hours(z['i'],z['m'],z['c'].astype(float)); d=make(v,60); F=[]
    for s in range(0,len(H),1024): F+=d.step(H[s:s+1024])
    t,seed,kind=f.split('/')[-1][:-4].rsplit('_',2); on=365*24; sw=120*24
    fl=[x for x in F if x.kind=='fault']; pre=[x for x in fl if x.hour<on and not(kind=='swap' and sw<=x.hour<sw+48)]
    return dict(t=t,seed=seed,kind=kind,v=v,false=len(pre),afterswap=sum(x.hour>=sw+48 for x in pre) if kind=='swap' else 0,swapseen=any(sw<=x.hour<sw+48 for x in F),hit=any(x.hour>=on for x in fl),anyhit=any(x.hour>=on and x.kind!='operation' for x in F),op=sum(x.kind=='operation' and x.hour<on for x in F),ch=sum(x.kind=='changed' and x.hour<on for x in F),mem=[len(w.life) for w in d.watches],sec=time.time()-t0)
if __name__=='__main__':
    vs=sys.argv[2].split(','); files=[f for f in sorted(glob.glob('yr/*.npz')) if any(f'_{s}_' in f for s in sys.argv[1].split(','))]
    with get_context('spawn').Pool(4) as p: R=p.map(one,[(f,v) for f in files for v in vs],chunksize=1)
    for v in vs:
        r=[x for x in R if x['v']==v]; print('==',v,'sec/asset-year %.1f'%np.mean([x['sec'] for x in r]),'memory h median',np.median([x['mem'] for x in r],0),'max',np.max([x['mem'] for x in r],0))
        for k in('machine','sensor','swap'):
            q=[x for x in r if x['kind']==k]; print('  ',k,'n',len(q),'false',sum(x['false'] for x in q),dict(collections.Counter({x['t']:0 for x in q}))and{t:sum(x['false'] for x in q if x['t']==t) for t in sorted({x['t'] for x in q}) if sum(x['false'] for x in q if x['t']==t)},'fault found',sum(x['hit'] for x in q),'fault or changed',sum(x['anyhit'] for x in q),'| changed',sum(x['ch'] for x in q),'operation',sum(x['op'] for x in q),'| after swap',sum(x['afterswap'] for x in q),'swap seen',sum(x['swapseen'] for x in q))
