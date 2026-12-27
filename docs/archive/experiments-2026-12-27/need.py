import sys,glob,collections; sys.path.insert(0,'src')
import numpy as np, detector as D
from statistics import NormalDist
def need(ref,life_n):
    out=[]
    ws=[w.normal for w in ref.witnesses] if hasattr(ref,'witnesses') else ref.normals
    d=len(ws[0].span); z=NormalDist().inv_cdf(1-0.5/(8766*d*2)); nu=z**4/8
    L=[]
    for N in ws:
        half=len_=life_n/2; k=np.where(N.live,(2*N.neff/(N.dof+1)),np.nan)  # kurtosis-1
        L.append((nu+1)*k/2*N.span*2)
    return z,nu,np.nanmax(L,0)
def show(name,H,rows):
    r=[]
    for n in(512,1024,2048,4096,8192):
        if n>len(H): break
        for cls in(D.Relations,D.Levels):
            z,nu,L=need(cls(H[:n],rows),n); r.append((n,cls.__name__[0],round(nu),'median',int(np.median(L)),'max',int(L.max())))
    print(name,r)
for f in sorted(glob.glob('yr/*_20000_machine.npz')): z=np.load(f); show(f[3:-18],D.Hours(z['i'],z['m'],z['c'].astype(float)),60)
for f in('cache/metro2gps.npz','metro.npz'): z=np.load(f,allow_pickle=True); show(f,D.Hours(z['i'],z['m'],z['c']),int(z['rows']))
