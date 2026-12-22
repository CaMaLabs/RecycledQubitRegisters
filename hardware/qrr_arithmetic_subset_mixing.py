import numpy as np
from itertools import combinations, product
from math import isqrt
import json

def prime(n):
    return n>=2 and all(n%d for d in range(2,isqrt(n)+1))

def mix(s, masks, beta):
    for mask in masks:
        s=np.cos(beta)*s-1j*np.sin(beta)*s[:,x^mask]
    return s

for w in (5,6,7,8,9,10):
    m=w-1; M=1<<m; x=np.arange(M); p=2*x+1
    primes=[v for v in range(1<<(w-1),1<<w) if prime(v)]
    cases=list(combinations(primes,2))
    rng=np.random.default_rng(200+w); rng.shuffle(cases)
    cases=cases[:1000]
    N=np.array([a*b for a,b in cases])
    inv=np.array([pow(int(v),-1,1<<w) for v in p])
    q=(N[:,None]*inv[None,:])%(1<<w)
    residual=(p[None,:]*q-N[:,None])//(1<<w)
    good=residual==0
    assert np.all(good.sum(axis=1)==2)
    cut=len(N)//2
    # Local arithmetic mismatch costs, including all high product bits.
    r=(residual%(1<<w)).astype(np.int64)
    bits=np.stack([(r>>k)&1 for k in range(w)],axis=-1)
    cost=bits.sum(axis=-1)/w
    overlap=(bits[:,:,:-1]|bits[:,:,1:]).sum(axis=-1)/(w-1)
    # Matched number of commuting Pauli-X rotations per layer.
    single=[1<<i for i in range(m)]
    pair=[(1<<i)|(1<<(i+1)) for i in range(m-1)]+[1]
    hybrid=[(1<<i)|(1<<(i+1)) if i%2==0 and i<m-1 else 1<<i for i in range(m)]
    # Include a uniform baseline and graph-phase structured initialization.
    init=np.ones(M,dtype=complex)/np.sqrt(M)
    graph=init.copy()
    for i in range(m-1): graph*=1-2*((x>>i)&(x>>(i+1))&1)
    for name,masks in [('single',single),('overlap',pair),('hybrid',hybrid)]:
        for initial,start in [('uniform',init),('graph_phase',graph)]:
            for layers in (1,2,3):
                best=None
                for gamma,beta,weight in product((0.,1.,2.,4.,6.),(.15,.35,.65,1.),(0.,.5)):
                    c=(1-weight)*cost+weight*overlap
                    s=np.broadcast_to(start,(len(N),M)).copy()
                    for _ in range(layers):
                        s=mix(s*np.exp(-1j*gamma*c),masks,beta)
                    prob=abs(s)**2
                    assert np.allclose(prob.sum(axis=1),1)
                    success=(prob*good).sum(axis=1)
                    score=success[:cut].mean()
                    if best is None or score>best[0]:
                        best=(score,gamma,beta,weight,success[cut:].copy())
                score,gamma,beta,weight,held=best
                print(json.dumps(dict(width=w,cases=len(N),heldout=len(held),mixer=name,initial=initial,layers=layers,baseline=2/M,train=float(score),test=float(held.mean()),median=float(np.median(held)),zero_rate=float(np.mean(held<1e-12)),gamma=gamma,beta=beta,overlap_weight=weight,phase_calls=layers,mixer_rotations=layers*len(masks),gate_cost_not_compiled=True)),flush=True)
    # Classical uniform random candidate, evaluate same number of residuals.
    for layers in (1,2,3):
        print(json.dumps(dict(width=w,control='classical_independent_trials',trials=layers,success=1-(1-2/M)**layers)),flush=True)
