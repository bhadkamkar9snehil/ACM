import sys,glob,csv; sys.path.insert(0,'.')
import numpy as np
from v3 import *
from v3 import _span
def load(f):
    r=list(csv.reader(open(f),delimiter=';'));return np.array([q[1:9] for q in r[1:]],float),(np.array([float(q[9]) for q in r[1:]]) if len(r[0])>9 else None)
D='data/skab/data/'; N,_=load(D+'anomaly-free/anomaly-free.csv'); 
def judge(nx,xs):
    """reference nx (split in two models), then each later record in xs"""
    d=nx.shape[1];h=len(nx)//120;nx=nx[:h*120];mu=nx[:240].mean(0);sd=nx[:240].std(0);sd[sd==0]=1
    F=feats(nx,1,0,mu,sd)[1][:,:,0];a,b=F[:h*60],F[h*60:];O=[[c for c in range(d) if c!=j] for j in range(d)]
    m1=[fitm(a[:,O[j]],a[:,j]) for j in range(d)];m2=[fitm(b[:,O[j]],b[:,j]) for j in range(d)]
    res=lambda m,Z:np.stack([hour(Z[:,j]-m[j](Z[:,O[j]])[0]) for j in range(d)],1); lv=lambda m,Z:np.stack([m[j](Z[:,O[j]])[1][:len(Z)//60*60].reshape(-1,60).mean(1) for j in range(d)],1)
    r1,r2=res(m1,b),res(m2,a);L=lv(m1,b).max(0);out=[]
    for x in xs:
        Z=(x-mu)/sd;l=lv(m1,Z);ok=l<=L
        out.append((detect([r1,r2],[res(m1,Z),res(m2,Z)],ok,False),detect([r1,r2],[res(m1,Z),res(m2,Z)],np.ones_like(ok),False),ok.mean()))
    return out,h,[_span(r1),_span(r2)]
k=len(N)//2; o,h,sp=judge(N[:k],[N[k:]]); print('normal half vs half: hit gated',o[0][0],'ungated',o[0][1],'familiar share',round(o[0][2],2))
files=[f for g in('valve1','valve2','other') for f in sorted(glob.glob(D+g+'/*.csv'))]; E=[load(f) for f in files]
o,h,sp=judge(N,[e[0] for e in E]); print('ref minutes',h,'spans',sp)
for name,i in(('gated',0),('no gate',1)):
    n=pre=hit=0;dl=[]
    for (x,y),q in zip(E,o):
        if not y.any(): continue
        n+=1;on=int(np.flatnonzero(y)[0]);w=q[i]
        if w is None: continue
        if (w[0]+1)*60<=on: pre+=1
        else: hit+=1;dl.append((w[0]+1)*60-on)
    print(name,n,'records; before onset',pre,'after onset',hit,'median delay s',np.median(dl) if dl else None)
print('familiar share per record',np.round([q[2] for q in o],2))
# own-start reference: each record's rows before its first anomaly are its only healthy life
n=pre=hit=0;dl=[]
for (x,y) in E:
    if not y.any(): continue
    on=int(np.flatnonzero(y)[0]); 
    if on<480: continue
    n+=1; q=judge(x[:on-on%120],[x[on-on%120:]])[0][0][1]
    if q: hit+=1;dl.append((q[0]+1)*60)
print('own start as reference (no gate):',n,'records, found',hit,'median delay s',np.median(dl) if dl else None)
