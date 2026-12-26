import v3j,collections
import numpy as np
from bench import cases as C
from multiprocessing import get_context
def f(s):
    c=C.make_case('pump',s); return [(e,c.columns[j],w) for e,j,w in v3j.replay(c.x,which=['X'])['X']]
if __name__=='__main__':
    with get_context('spawn').Pool(4) as p: R=[q for r in p.map(f,range(9100,9140)) for q in r]
    for i,n in((1,'channel'),(2,'window h')): print(n,collections.Counter(q[i] for q in R).most_common())
    ep=lambda h:max(e for e in(24*2**k for k in range(6)) if e<=h)
    print('epoch start h',sorted(collections.Counter(ep(q[0]) for q in R).items())); print(sorted(R)[:40])
