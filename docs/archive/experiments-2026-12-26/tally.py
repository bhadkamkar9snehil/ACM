import json,sys,statistics as st
R=[r for l in open(sys.argv[1]) for r in json.loads(l)];S=('hours','days','weeks','months');T=('pump','motor','batch','compressor','exchanger')
for v in dict.fromkeys(r['v'] for r in R):
    q=[r for r in R if r['v']==v];H=[r for r in q if r['k']=='healthy'];E=[r for r in q if r['k']!='healthy']
    print(v,'| healthy false',sum(r['pre'] for r in H),f"in {sum(r['yrs'] for r in H):.1f}y",{t:sum(r['pre'] for r in H if r['t']==t) for t in T},'stray',sum(r['pre'] for r in E),'of',len(E))
    for k in('machine','sensor','new_state'):
        f=lambda s:[r for r in E if (r['k'],r['st'])==(k,s)]
        d=[r['delay'] for s in S for r in f(s) if r['det']]
        print('   ',k,'/'.join(str(sum(r['det'] for r in f(s))) for s in S),'of',len(f('days')),'median h',st.median(d) if d else None,'right ch',sum(r['chan'] for s in S for r in f(s)))
