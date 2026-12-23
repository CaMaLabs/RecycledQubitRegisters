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
 def evaluate(ns,mode,rounds,order,structured):
  r,good=data(ns);shape=r.shape
  support=np.broadcast_to((p>=1<<(w-1)) if structured else np.ones(M,bool),shape)
  a=support.astype(complex);a/=np.linalg.norm(a,axis=1)[:,None]
  initial=a.copy(); stages=[];calls=0
  # Nested residual predicates, each marking all candidates consistent with the selected bits.
  for k in range(2,w+1,2):
   mask=(1<<k)-1 if order=='low' else ((1<<k)-1)<<(w-k)
   valid=(r&mask)==0
   if mode=='global':valid=good
   for _ in range(rounds):
    a*=np.where(valid,-1,1)
    # Reflection about the original prepared state, not a free reflection about a filtered state.
    a=2*initial*np.sum(initial.conj()*a,axis=1)[:,None]-a
    calls+=1
   stages.append(float(np.mean(np.sum(abs(a)**2*good,axis=1))))
  assert np.allclose(np.sum(abs(a)**2,axis=1),1)
  return np.sum(abs(a)**2*good,axis=1),calls,stages
 for structured,mode in product((False,True),('progressive','global')):
  for rounds in (1,2,4,8):
   order=max(('low','high'),key=lambda o:evaluate(train,mode,rounds,o,structured)[0].mean())
   v,c,stages=evaluate(test,mode,rounds,order,structured)
   base=(4 if structured else 2)/M
   print(json.dumps(dict(width=w,mode=mode,structured=structured,rounds_per_stage=rounds,order=order,oracle_calls=c,heldout=len(test),mean=float(v.mean()),median=float(np.median(v)),minimum=float(v.min()),above_10=float(np.mean(v>=.1)),above_50=float(np.mean(v>=.5)),above_90=float(np.mean(v>=.9)),grover_equal_calls=float(np.sin((2*c+1)*np.arcsin(np.sqrt(base)))**2),stages=stages,postselection=False,gate_cost_not_compiled=True)),flush=True)
 # Exact nested support sizes: diagnostic only, no free state preparation claimed.
 r,good=data(test)
 for k in range(2,w+1,2):
  print(json.dumps(dict(width=w,diagnostic='nested_support',bits=k,mean_survivors=float(np.mean(((r&((1<<k)-1))==0).sum(1))))),flush=True)
