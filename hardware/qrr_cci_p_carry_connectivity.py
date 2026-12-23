import numpy as np,json
from scipy.optimize import minimize
from sympy import primerange
from collections import deque
def instance(w,N,e,mode):
 p=np.arange((1<<(w-1))+1,1<<w,2,dtype=np.int64)
 q=np.array([N*pow(int(x),-1,1<<w)%(1<<w) for x in p])
 r=(p*q-N)//(1<<w);valid=r%(1<<e)==0;good=r==0
 idx=np.flatnonzero(valid);r=r[idx];good=good[idx]
 lookup={int(v):i for i,v in enumerate(idx)}
 masks=[1<<b for b in range(w-2)]
 if mode!='single':masks += [(1<<b)|(1<<(b+d)) for d in (1,2,4) for b in range(w-2-d)]
 if mode in ('triple','quad','carry'):
  masks += [(7<<b) for b in range(w-4)]
 if mode in ('quad','carry'):
  masks += [(15<<b) for b in range(w-5)]
 masks=list(dict.fromkeys(masks))
 edges=[]
 for m in masks:
  pairs=[(i,lookup[int(v)^m]) for i,v in enumerate(idx) if int(v)^m in lookup and int(v)<(int(v)^m)]
  if pairs:edges.append(np.array(pairs).T)
 if mode=='carry':
  # Reversible candidate increments with carry propagation, split into disjoint matchings.
  for d in (1,2,4,8,16):
   for parity in (0,1):
    pairs=[(i,lookup[int(v)+d]) for i,v in enumerate(idx) if (int(v)//d)%2==parity and int(v)+d in lookup]
    # parity=1 edges also form disjoint matchings.
    if pairs:edges.append(np.array(pairs).T)
 seen=set(np.flatnonzero(good));todo=deque(seen);adj=[[] for _ in idx]
 for i,j in edges:
  for u,v in zip(i,j):adj[u].append(v);adj[v].append(u)
 while todo:
  for v in adj[todo.popleft()]:
   if v not in seen:seen.add(v);todo.append(v)
 return r,good,edges,len(seen)/len(idx)
def evaluate(inst,x):
 r,g,edges,bound=inst;a=np.ones(len(r),complex)/np.sqrt(len(r))
 h=np.array([abs(int(v)).bit_count() for v in r])
 for gamma,beta in np.reshape(x,(-1,2)):
  a*=np.exp(-1j*gamma*h)
  for i,j in edges:
   u=a[i].copy();v=a[j].copy();a[i]=np.cos(beta)*u-1j*np.sin(beta)*v;a[j]=np.cos(beta)*v-1j*np.sin(beta)*u
 return float(np.sum(abs(a[g])**2))
for w in (8,10,12,14):
 rng=np.random.default_rng(41893+w);pr=np.array(list(primerange(1<<(w-1),1<<w)));rng.shuffle(pr)
 from itertools import combinations
 train_pool=pr[:len(pr)//2];test_pool=pr[len(pr)//2:]
 def products(pool,count):
  pairs=list(combinations(map(int,pool),2))
  return [pairs[i][0]*pairs[i][1] for i in rng.choice(len(pairs),count,replace=False)]
 ns=products(train_pool,4)+products(test_pool,12)
 assert not set(train_pool)&set(test_pool)
 assert len(set(ns))==16
 for e in (2,4,6):
  for mode in ('single','overlap','triple','quad','carry'):
   ins=[instance(w,N,e,mode) for N in ns];tr=ins[:4];te=ins[4:]
   for depth in (2,4):
    starts=[np.tile([.3,.2],depth)]+[rng.uniform(-np.pi,np.pi,2*depth) for _ in range(3)]
    fits=[minimize(lambda x:-np.mean([evaluate(t,x) for t in tr]),x,method='L-BFGS-B',options={'maxiter':50}) for x in starts]
    x=min(fits,key=lambda z:z.fun).x
    p=[evaluate(t,x) for t in te];base=[float(t[1].mean()) for t in te];bounds=[t[3] for t in te]
    assert all(a<=b+1e-8 for a,b in zip(p,bounds))
    print(json.dumps(dict(width=w,prefix=e,mode=mode,depth=depth,train=float(np.mean([evaluate(t,x) for t in tr])),mean=float(np.mean(p)),minimum=min(p),baseline=float(np.mean(base)),reachable_bound=float(np.mean(bounds)),phases=x.tolist(),heldout=len(te),edge_layers=float(np.mean([len(t[2]) for t in te])),pair_rotations=float(np.mean([sum(len(i) for i,j in t[2])*depth for t in te])),note='conditional input; membership and preparation costs excluded; carry increments are candidate-index proxies')),flush=True)
