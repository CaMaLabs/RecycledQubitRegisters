import numpy as np, math, random,json
def sample(w,seed):
 rng=random.Random(seed);ps=[]
 while len(ps)<64:
  p=rng.randrange((1<<(w-1))+1,1<<w,2)
  if p not in ps and all(p%d for d in range(3,math.isqrt(p)+1,2)):ps.append(p)
 p=np.arange((1<<(w-1))+1,1<<w,2,dtype=np.int64);inv=p.copy()
 for _ in range(5):inv=(inv*(2-p*inv))&((1<<w)-1)
 def group(pool,n):
  out=[]
  for _ in range(n):
   N=math.prod(rng.sample(pool,2));q=(N*inv)&((1<<w)-1);r=(p*q-N)//(1<<w)
   counts=np.array([np.count_nonzero((r&((1<<k)-1))==0) for k in range(w+1)])
   assert counts[-1]==2
   out.append(np.sqrt(np.r_[counts[:-1]-counts[1:],counts[-1]]/len(p)))
  return np.array(out,dtype=complex)
 return group(ps[:32],8),group(ps[32:],24)
def apply(a,end,rounds,gamma,phi):
 prev=a.copy();a=a.copy()
 for _ in range(rounds):
  a[:,end:]*=np.exp(1j*gamma)
  a+=(np.exp(1j*phi)-1)*prev*np.sum(prev.conj()*a,axis=1)[:,None]
 return a
def train(a,w,step,adaptive):
 schedule=[];calls=0
 for end in list(range(step,w,step))+[w]:
  opts=[]
  for r in (1,2,3):
   for g in (np.linspace(0,np.pi,13)[1:] if adaptive else [np.pi]):
    for ph in (np.linspace(0,2*np.pi,25)[1:] if adaptive else [np.pi]):
     b=apply(a,end,r,g,ph);prob=np.sum(abs(b[:,end:])**2,axis=1)
     opts.append((float(np.mean(prob))-.001*r,r,g,ph,b))
  _,r,g,ph,a=max(opts,key=lambda x:x[0]);schedule.append((end,r,float(g),float(ph)));calls=(2*r+1)*calls+r
 return schedule,calls,float(np.mean(abs(a[:,-1])**2))
for w in (16,20,22,24):
 tr,te=sample(w,3871+w)
 for adaptive in (False,True):
  candidates=[train(tr,w,s,adaptive) for s in (3,4,5,6,7,8)]
  schedule,calls,_=min(candidates,key=lambda x:(max(0,.99-x[2]),x[1]/max(x[2],1e-15)))
  a=te.copy()
  for end,r,g,ph in schedule:a=apply(a,end,r,g,ph)
  p=abs(a[:,-1])**2
  print(json.dumps(dict(width=w,adaptive=adaptive,heldout=len(p),success=float(p.mean()),minimum=float(p.min()),oracle_calls=calls,schedule=schedule,grouped_exact=True)),flush=True)
