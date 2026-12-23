import numpy as np,json
from math import isqrt
from itertools import product
def prime(n):return n>=2 and all(n%d for d in range(2,isqrt(n)+1))
for w in (8,10,12,14,16):
 M=1<<(w-1);x=np.arange(M);p=2*x+1
 inv=np.array([pow(int(v),-1,1<<w) for v in p])
 rng=np.random.default_rng(8410+w)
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
 def evaluate(ns,window,overlap,mode,structured):
  r,good=data(ns)
  support=np.broadcast_to((p>=1<<(w-1)) if structured else np.ones(M,bool),r.shape)
  a=support.astype(complex);a/=np.linalg.norm(a,axis=1)[:,None]
  costs=np.zeros(w,dtype=np.int64);stages=[];covered=0
  start=0
  while start<w:
   end=min(w,start+window);local=((1<<(end-start))-1)<<start
   covered|=local
   mask=covered if mode=='prefix' else local
   valid=(r&mask)==0
   prev=a.copy()
   a*=np.where(valid,-1,1)
   a=2*prev*np.sum(prev.conj()*a,axis=1)[:,None]-a
   costs*=3;costs[end-1]+=1
   stages.append(dict(start=start,end=end,local_mass=float(np.mean(np.sum(abs(a)**2*valid,axis=1))),stitched_mass=float(np.mean(np.sum(abs(a)**2*((r&covered)==0),axis=1)))))
   if end==w:break
   start=end-overlap
  # Full consistency verification/amplification; no projection or postselection.
  prev=a.copy()
  for _ in range(2):
   a*=np.where(good,-1,1)
   a=2*prev*np.sum(prev.conj()*a,axis=1)[:,None]-a
  costs*=5;costs[-1]+=2
  assert np.allclose(np.sum(abs(a)**2,axis=1),1)
  return np.sum(abs(a)**2*good,axis=1),costs,stages
 for structured in (False,True):
  configs=[(win,ov,mode) for win in (3,4,5,6) for ov in (0,1,2) if ov<win for mode in ('local','prefix')]
  # Freeze one winner per mode using training only; report all heldout winners.
  for mode in ('local','prefix'):
   def score(c):
    v,cost,_=evaluate(train,*c,structured)
    return v.mean()/max(1,cost.sum())**.5
   best=max((c for c in configs if c[2]==mode),key=score)
   v,cost,stages=evaluate(test,*best,structured)
   base=(4 if structured else 2)/M
   opt=min(int(cost.sum()),round(np.pi/(4*np.arcsin(np.sqrt(base)))-.5))
   print(json.dumps(dict(width=w,structured=structured,window=best[0],overlap=best[1],mode=mode,mean=float(v.mean()),minimum=float(v.min()),above90=float(np.mean(v>=.9)),calls=int(cost.sum()),calls_by_highest_bit=cost.tolist(),weighted_prefix_proxy=int(cost@np.arange(1,w+1)),grover_budget=float(np.sin((2*opt+1)*np.arcsin(np.sqrt(base)))**2),grover_calls=opt,heldout=len(test),stages=stages,postselection=False)),flush=True)
