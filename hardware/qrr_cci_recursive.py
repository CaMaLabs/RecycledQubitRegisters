import numpy as np,json
from math import isqrt
from itertools import product
def prime(n):return n>=2 and all(n%d for d in range(2,isqrt(n)+1))
for w in (8,10,12):
 M=1<<(w-1);x=np.arange(M);p=2*x+1
 inv=np.array([pow(int(v),-1,1<<w) for v in p])
 rng=np.random.default_rng(6410+w)
 primes=np.array([v for v in range(1<<(w-1),1<<w) if prime(v)]);rng.shuffle(primes)
 def sample(pool,n):
  out=set()
  while len(out)<n:
   a,b=rng.choice(pool,2,replace=False);out.add(int(a)*int(b))
  return np.array(sorted(out))
 train=sample(primes[:len(primes)//2],8);test=sample(primes[len(primes)//2:],32)
 def data(ns):
  q=ns[:,None]*inv[None,:]%(1<<w);r=(p[None,:]*q-ns[:,None])//(1<<w)
  good=r==0;assert np.all(good.sum(1)==2)
  return r,good
 # Recursive reflection about the actual previous prepared state.
 def evaluate(ns,step,policy,structured):
  r,good=data(ns)
  support=np.broadcast_to((p>=1<<(w-1)) if structured else np.ones(M,bool),r.shape)
  a=support.astype(complex);a/=np.linalg.norm(a,axis=1)[:,None]
  calls=0;stages=[]
  for k in range(step,w+step,step):
   k=min(k,w);valid=(r&((1<<k)-1))==0
   prev=a.copy()
   prob=np.sum(abs(prev)**2*valid,axis=1)
   # Fixed schedule chosen without per-instance knowledge of success probability.
   if policy=='one': rounds=1
   elif policy=='two': rounds=2
   else: rounds=1 if k<w else 2
   for _ in range(rounds):
    a*=np.where(valid,-1,1)
    a=2*prev*np.sum(prev.conj()*a,axis=1)[:,None]-a
   calls=(2*rounds+1)*calls+rounds
   assert np.allclose(np.sum(abs(a)**2,axis=1),1)
   stages.append(dict(bits=k,marked_before=float(prob.mean()),marked_after=float(np.mean(np.sum(abs(a)**2*valid,axis=1))),expanded_oracle_calls=calls))
  return np.sum(abs(a)**2*good,axis=1),calls,stages
 for structured,step,policy in product((False,True),(1,2,3,4),('one','two','final_two')):
  v,c,stages=evaluate(test,step,policy,structured)
  base=(4 if structured else 2)/M
  optimal=min(c,max(0,round(np.pi/(4*np.arcsin(np.sqrt(base)))-.5)))
  print(json.dumps(dict(width=w,structured=structured,step=step,policy=policy,heldout=len(test),mean=float(v.mean()),minimum=float(v.min()),median=float(np.median(v)),above_90=float(np.mean(v>=.9)),expanded_oracle_calls=c,grover_budget=float(np.sin((2*optimal+1)*np.arcsin(np.sqrt(base)))**2),grover_rounds=optimal,stages=stages,postselection=False,gate_cost_not_compiled=True)),flush=True)
