import numpy as np
from itertools import combinations
from math import isqrt
import json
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
for w in (5,6,7,8,9,10):
    m=w-1; M=1<<m; x=np.arange(M); p=2*x+1
    edges=[[],[(i,i+1) for i in range(m-1)],[(0,i) for i in range(1,m)],[(i,j) for i in range(m) for j in range(i+1,min(m,i+3))]]
    G=[]
    for es in edges:
        phase=np.zeros(M,dtype=int)
        for a,b in es: phase^=(x>>a)&(x>>b)&1
        G.append(fwht(1.-2*phase)/M)
    G[0]=np.ones(M)/np.sqrt(M) # explicit uniform coverage branch
    G=np.array(G)
    H=np.array([[1,1,1,1],[1,-1,1,-1],[1,1,-1,-1],[1,-1,-1,1]])/2
    primes=[v for v in range(1<<(w-1),1<<w) if prime(v)]
    cases=list(combinations(primes,2))
    rng=np.random.default_rng(102+w); rng.shuffle(cases)
    cases=cases[:1000]
    rows=[]
    for a,b in cases:
        N=a*b
        q=np.array([(N*pow(int(v),-1,1<<w))%(1<<w) for v in p])
        # Public partial product constraints, no factor labels in preparation.
        residual=(p*q-N)//(1<<w)
        for bits in (0,1,2,3):
            phase=np.ones_like(G,dtype=np.complex128)
            for j in range(1,4):
                if bits: phase[j]=np.exp(1j*np.pi*((residual%(1<<bits))*j)/(1<<bits))
            branches=G*phase/2
            out=H@branches
            prob=abs(out)**2
            mix=np.sum(abs(branches)**2,axis=0)
            assert np.allclose(prob.sum(axis=0),mix)
            assert np.isclose(prob.sum(),1)
            good=[(a-1)//2,(b-1)//2]
            joint=prob[:,good].sum(axis=1)
            mass=prob.sum(axis=1)
            # Branch 0 is predetermined; report joint and conditional separately.
            rows.append((bits,float(joint[0]),float(mass[0]),float(mix[good].sum()),float(joint.sum()),float(np.min(mix))))
    for bits in (0,1,2,3):
        r=np.array([v[1:] for v in rows if v[0]==bits])
        print(json.dumps(dict(width=w,cases=len(r),phase_bits=bits,uniform=2/M,joint_port0=float(r[:,0].mean()),port0_mass=float(r[:,1].mean()),conditional_port0=float(r[:,0].sum()/r[:,1].sum()),classical_mix=float(r[:,2].mean()),all_ports=float(r[:,3].mean()),minimum_coverage=float(r[:,4].min()),zero_joint_rate=float(np.mean(r[:,0]<1e-15)),arithmetic_phase_cost_not_compiled=True)),flush=True)
