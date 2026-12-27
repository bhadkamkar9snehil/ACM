import sys,warnings; warnings.filterwarnings('ignore'); sys.path.insert(0,'src')
import numpy as np, detector as D
def look(name,H,rows):
    d=D.Detector(rows); log={0:[],1:[]}
    for q,w in enumerate(d.watches):
        o=w._define
        def f(w=w,o=o,q=q):
            n0=len(w.life); r=o(); log[q].append((n0,len(w.life),r.memory,int(w.live.index[0]-H.index[0]) if len(w.live) else -1)); return r
        w._define=f
    for s in range(0,len(H),512): d.step(H[s:s+512])
    for q,w in enumerate(d.watches):
        seen,_=D.episodes(w.ref,w.live); op=[(e.finding.kind,e.finding.channel,int(live_i(w,e.claimed)-H.index[0])) for e in seen if e.released is None]
        print(name,['relations','levels'][q],'(life offered, kept, memory worth, at hour)',log[q][-7:],'| current one judges',len(w.live),'h of',len(H),'| open now',op[:6])
def live_i(w,k): return w.live.index[k]
for f in sys.argv[1:]:
    z=np.load(f,allow_pickle=True); look(f,D.Hours(z['i'],z['m'],z['c'].astype(float)),int(z['rows']) if 'rows' in z else 60)
