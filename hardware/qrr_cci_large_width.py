import numpy as np
from itertools import combinations,product
from math import isqrt
import json
def prime(n): return n>=2 and all(n%d for d in range(2,isqrt(n)+1))
import sys
for w in (int(sys.argv[1]),):
 m=w-1; M=1<<m; x=np.arange(M); p=2*x+1
 rng=np.random.default_rng(2027+w)
 primes=np.array([v for v in range(1<<(w-1),1<<w) if prime(v)])
 rng.shuffle(primes)
 inv=np.array([pow(int(v),-1,1<<w) for v in p])
 masks={'single':[1<<i for i in range(m)],'hybrid':[(3<<i) if i%2==0 and i<m-1 else 1<<i for i in range(m)],'hierarchical':[1<<i for i in range(m)]+[(1<<i)|(1<<(i+d)) for d in (1,2,4,8) for i in range(0,m-d,2*d)]}
 def sample(pool,n):
  pairs=list(combinations(pool,2)) if len(pool)<100 else None
  if pairs is not None:
   rng.shuffle(pairs); return np.array([int(a)*int(b) for a,b in pairs[:n]])
  out=set()
  while len(out)<n:
   a,b=rng.choice(pool,2,replace=False); out.add(int(a)*int(b))
  return np.array(sorted(out))
 train=sample(primes[:len(primes)//2],8)
 test=sample(primes[len(primes)//2:],32)
 def evaluate(N,name,layers,gamma,beta,weight,adaptive):
  scores=[]
  for start in range(0,len(N),4):
   ns=N[start:start+4,None]; q=(ns*inv[None,:])%(1<<w)
   r=(p[None,:]*q-ns)//(1<<w); good=r==0
   assert np.all(good.sum(axis=1)==2)
   bits=[((r%(1<<w))>>k)&1 for k in range(w)]
   c=(1-weight)*sum(bits)/w+weight*sum(a|b for a,b in zip(bits,bits[1:]))/(w-1)
   s=np.full(r.shape,1/np.sqrt(M),dtype=complex)
   for k in range(layers):
    g=gamma*(1+(k/(max(1,layers-1))-.5)*.6) if adaptive else gamma
    b=beta*(1-(k/(max(1,layers-1))-.5)*.6) if adaptive else beta
    s*=np.exp(-1j*g*c)
    for mask in masks[name]: s=np.cos(b)*s-1j*np.sin(b)*s[:,x^mask]
   prob=abs(s)**2; assert np.allclose(prob.sum(axis=1),1)
   scores.extend((prob*good).sum(axis=1))
  return np.array(scores)
 for name in ('single','hierarchical'):
  for layers in (6,):
   configs=list(product((4.,6.,8.),(.25,.35), (0.,.5),(False,True)))
   configs=list(product((4.,6.,8.),(.05,.10,.15) if name=='hierarchical' else (.15,.25),(0.,.5),(False,True)))
   best=max(configs,key=lambda c:evaluate(train,name,layers,*c).mean())
   held=evaluate(test,name,layers,*best)
   base=2/M
   theta=np.arcsin(np.sqrt(np.clip(held,0,1)))
   amplified=float(np.mean(np.sin(3*theta)**2))
   print(json.dumps(dict(width=w,mixer=name,layers=layers,params=best,heldout=len(test),mean=float(held.mean()),median=float(np.median(held)),baseline=base,gain=float(held.mean()/base),grover_same_phase_calls=float(np.sin((2*layers+1)*np.arcsin(np.sqrt(base)))**2),rotations=layers*len(masks[name]),zero_rate=float(np.mean(held<1e-12)),prime_disjoint=True,cci_plus_one_grover=float(amplified),matched_width_baseline=4/M,gate_cost_not_compiled=True)),flush=True)
