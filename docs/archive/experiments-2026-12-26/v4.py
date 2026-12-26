"""Tests two fixes for v2's false alarms, one at a time:
 S = spread measured at the window's own length (block means of w hours), dof from the number of such blocks;
 X = agreement of two models fitted on disjoint halves, each judged on the other half;
 M = model chosen on a slice used for nothing else (fit 1/2, choose 1/4, calibrate 1/4).
Gate for all: place without the judged channel (knn) and leverage."""
import sys,json,time; sys.path.insert(0,'/home/user/ACM/src')
import numpy as np
from scipy.special import stdtr
from multiprocessing import get_context
from bench import cases as C
from bench.paired import _span
from sep import feats
from v2 import fitm,hour,mdc,BY
V=['span','S','X','S+X','S+M','S+X, no gate']
FX={'linear':lambda F,S:F[:,S,0],'mem':lambda F,S:F[:,S].reshape(len(F),-1),'quad':lambda F,S:np.hstack([F[:,S].reshape(len(F),-1),F[:,S].reshape(len(F),-1)**2])}
def pw(ref,m,w,bywin):
    """two-sided p for window means m (.. ) of one channel"""
    q=w if bywin else 1; nb=len(ref)//q
    if nb<4: return None
    b=ref[len(ref)-nb*q:].reshape(nb,q).mean(1); c=ref.mean(); s=b.std(ddof=1)
    if s<=0: return None
    sp=_span(b[:,None])[0]; k=max(3,(((b-c)/s)**4).mean()); nu=2*(nb/sp)/(k-1)-1
    if nu<1: return None
    kk=1 if bywin else max(w/sp,1)
    z=(m-c)/(s*np.sqrt(1/kk+sp/nb)); p=2*stdtr(nu,-abs(z)); return np.where((m>b.max())|(m<b.min()) if bywin else (m>ref.max())|(m<ref.min()),p,1.),np.sign(z)
def detect(refs,lives,ok,bywin,rec=False):
    d=ok.shape[1]; best=None; n=min(map(len,refs))
    for j in range(d):
        t=np.flatnonzero(ok[:,j]); w=1;i=0
        cs=[np.r_[0,np.cumsum(l[t,j])] for l in lives]
        while w<=max(1,n//2) and w<=len(t):
            i+=1; q=[pw(r[:,j],(c[w:]-c[:-w])/w,w,bywin) for r,c in zip(refs,cs)]
            if all(a is not None for a in q):
                p=q[0][0] if len(q)==1 else np.where(q[0][1]==q[1][1],np.maximum(q[0][0],q[1][0]),1.)
                h=np.flatnonzero(p*BY*d*i*(i+1)<=1)
                if rec:
                    gap=w+max(_span(r[:,[j]])[0] for r in refs)-1; g=[]
                    for sg in(-1,1):
                        q1=h[q[0][1][h]==sg]
                        if q1.size: g+=list(q1[q1>=q1[0]+gap][:1])
                    h=np.sort(np.array(g,int))
                if h.size and (best is None or t[h[0]+w-1]<best[0]): best=(int(t[h[0]+w-1]),j,w)
            w*=2
    return best
def replay(x,cap=1024,which=V):
    H=len(x)//60; x=x[:H*60]; d=x.shape[1]; hits={v:[] for v in which}; e0=24
    mu0=x[:240].mean(0); s0=x[:240].std(0); s0[s0==0]=1; _,FA=feats(x,1,0,mu0,s0)
    O=[[c for c in range(d) if c!=j] for j in range(d)]
    XH=FA[:,:,0].reshape(-1,60,d).mean(1)
    while e0<H:
        a=max(0,e0-cap); n=(e0-a)//2; mid=e0-n; a=mid-n; e1=min(H,e0+min(e0,cap)); st=max(1,n*60//6000)
        A=np.arange(a*60,mid*60,st); B=np.arange(mid*60,e0*60,st)
        def fr(m,j,idx,lo,hi):
            f=FX[m]; 
            if f(FA[:1],O[j]).shape[1]*2>len(idx) or FA[idx,j,0].std()==0: return None
            p,l=fitm(f(FA[idx],O[j]),FA[idx,j,0])(f(FA[lo*60:hi*60],O[j])); return hour(FA[lo*60:hi*60,j,0]-p),l.reshape(-1,60).mean(1)
        R1=np.zeros((e1-mid,d));L1=R1.copy();R2r=np.zeros((n,d));R2l=np.zeros((e1-e0,d));Rm=R1.copy();Lm=R1.copy(); h2=n//2
        for j in range(d):
            u=fr('linear',j,A,mid,e1)
            if u is None: continue
            R1[:,j],L1[:,j]=u; R2r[:,j]=fr('linear',j,B,a,mid)[0]; R2l[:,j]=fr('linear',j,B,e0,e1)[0]
            bm=np.inf
            for m in(('linear','mem','quad') if 'S+M' in which else ('linear',)):
                g=u if m=='linear' else fr(m,j,A,mid,e1)
                if g is not None:
                    q=mdc(g[0][:h2],d)[0]
                    if q<bm or m=='linear': bm=q; Rm[:,j],Lm[:,j]=g
        fam=np.ones((e1-e0,d),bool); z=XH[a:e1]; mu=XH[a:mid].mean(0); sd=FA[A][:,:,0].std(0); sd[sd==0]=1; Z=(z-mu)/sd
        zz=(FA[A][:,:,0]-mu)/sd; w,U=np.linalg.eigh(zz.T@zz/len(zz)); P=U[:,w>(1+np.sqrt(d/len(zz)))**2]
        for j in range(d):
            Pj=P.copy();Pj[j]=0;c=Z@Pj;sn=c[:n];D=np.concatenate([np.sqrt(((q[:,None]-sn[None])**2).sum(-1).min(1)) for q in np.array_split(c[n:],8) if len(q)])
            fam[:,j]=D[n:]<=D[:n].max()
        f1=fam&(L1[n:]<=L1[:n].max(0)); fm=fam&(Lm[n:]<=Lm[:n].max(0)); one=np.ones_like(fam)
        r1,l1=R1[:n],R1[n:]
        for v in which:
            if v=='S+M': h=detect([Rm[h2:n]],[Rm[n:]],fm,True)
            else: h=detect([r1,R2r] if 'X' in v else [r1],[l1,R2l] if 'X' in v else [l1],one if 'no gate' in v else f1,'S' in v,'recur' in v)
            if h: hits[v].append((e0+h[0],h[1],h[2]))
        e0=e1
    return hits
import gate
from bench.paired import PairedReference
VV=['X','X recur','X recur, no gate']
def rep(x):
    return {v:[q[:2] for q in h] for v,h in replay(x,which=VV).items()}
    B=x[:len(x)//60*60].reshape(-1,60,x.shape[1]); h=[];nxt=4;pr=None
    for i,b in enumerate(B):
        if i==nxt: pr=PairedReference(B[max(0,i-1024):i]); nxt=i+min(i,1024)
        if pr is None: continue
        j=pr.update(b)
        if j is not None: h.append((i,j))
    o['paired']=h; return o
def run(a):
    gate.V=VV; gate.replay=rep; return gate.run(a)
if __name__=='__main__':
    a=sys.argv; types=a[1].split(','); J=[(t,s,k,sh,st) for t in types for s in range(int(a[2]),int(a[3])) for k,sh in gate.EV for st in('hours','days','weeks','months')]+[(t,s,None,'','') for t in types for s in range(int(a[4]),int(a[5]))]
    R=[];t0=time.time()
    with get_context('spawn').Pool(4) as p, open(a[6],'w') as fo:
        for o in p.imap_unordered(run,J): R+=o; fo.write(json.dumps(o)+'\n'); fo.flush()
    print(len(J),'cases',round(time.time()-t0),'s')
