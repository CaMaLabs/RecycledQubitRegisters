import numpy as np
import itertools as it
import json
from math import isqrt
def prime(n):
    return n>=2 and all(n%d for d in range(2,isqrt(n)+1))
def fwht(a):
    a=a.copy()
    h=1
    while h<len(a):
        b=a.reshape(-1,2*h)
        x,y=b[:,:h].copy(),b[:,h:].copy()
        b[:,:h],b[:,h:]=x+y,x-y
        h*=2
    return a
for w in (5,6,7,8):
    m=w-1
    M=1<<m
    x=np.arange(M)
    p=2*x+1
    primes=[v for v in range(1<<(w-1),1<<w) if prime(v)]
    cases=[(a*b,a,b) for a,b in it.combinations(primes,2)]
    rng=np.random.default_rng(42+w)
    rng.shuffle(cases)
    cases=cases[:1000]
    train=cases[:len(cases)//2]
    test=cases[len(cases)//2:]
    edges=list(it.combinations(range(m),2))
    masks=range(1<<len(edges)) if m<=5 else sorted(set([0]+rng.integers(0,1<<len(edges),size=2048).tolist()))
    graphs=[]
    for mask in masks:
        phase=np.zeros(M,dtype=int)
        for k,(a,b) in enumerate(edges):
            if mask>>k&1: phase^=((x>>a)&(x>>b)&1)
        amp=fwht(1-2*phase)
        support=amp!=0
        prob=(amp/M)**2
        assert np.isclose(prob.sum(),1)
        assert np.allclose(prob[support],1/support.sum())
        graphs.append((int(mask),prob,int(support.sum())))
    P=np.array([g[1] for g in graphs])
    def scores(c):
        return P[:,[(a-1)//2 for _,a,b in c]]+P[:,[(b-1)//2 for _,a,b in c]]
    tr,te=scores(train),scores(test)
    base=2/M
    # Select using only public N residue at inference; training labels are separate.
    for mod in (1,4,8,16,32):
        selected=[]
        for j,(N,a,b) in enumerate(test):
            idx=[i for i,(n,_,__) in enumerate(train) if n%mod==N%mod]
            k=int(np.argmax(tr[:,idx].mean(axis=1))) if idx else -1
            selected.append(te[k,j] if k>=0 else base)
        print(json.dumps(dict(width=w,graphs=len(graphs),train=len(train),test=len(test),modulus=mod,baseline=base,heldout_mean=float(np.mean(selected)),zero_rate=float(np.mean(np.array(selected)==0)),oracle_upper_bound=float(te.max(axis=0).mean()),classical_uniform_support_equivalent=True)),flush=True)
