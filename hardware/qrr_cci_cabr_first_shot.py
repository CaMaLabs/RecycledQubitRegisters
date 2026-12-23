import json
from qiskit import QuantumCircuit,transpile
def multiply(w,k):
 # Product modulo 2**k, using controlled increments for each partial product.
 qc=QuantumCircuit(2*w+k)
 for i in range(w):
  for j in range(w):
   s=i+j
   if s>=k:continue
   for t in range(k-1,s-1,-1):
    qc.mcx([i,w+j]+list(range(2*w+s,2*w+t)),2*w+t)
 return qc
def oracle(w,start,end,N):
 k=w+end;mul=multiply(w,k);qc=QuantumCircuit(2*w+k+1)
 qc.compose(mul,range(2*w+k),inplace=True)
 bits=list(range(w+start,w+end))
 # With low product bits already equal to N, these product bits equal N iff the corresponding residual prefix is zero.
 # For a nonzero start, subtraction borrow can change the local residual window: use prefix predicates only.
 assert start==0
 for b in bits:
  if not (N>>b)&1:qc.x(2*w+b)
 qc.mcx([2*w+b for b in bits],2*w+k) if len(bits)>1 else qc.cx(2*w+bits[0],2*w+k)
 for b in bits:
  if not (N>>b)&1:qc.x(2*w+b)
 qc.compose(mul.inverse(),range(2*w+k),inplace=True)
 return qc
def simulate_basis(qc,x):
 for item in qc.data:
  op=item.operation;ids=[qc.find_bit(q).index for q in item.qubits]
  if op.name=='x':x^=1<<ids[0]
  elif op.name in ('cx','ccx') or op.name.startswith('mcx'):
   if all((x>>i)&1 for i in ids[:-1]):x^=1<<ids[-1]
  else:raise ValueError(op.name)
 return x
# Carry-aware controlled ripple addition using CDKM.
from qiskit.circuit.library import CDKMRippleCarryAdder
def ripple(w,k):
 qc=QuantumCircuit(2*w+k+k+1)
 # reusable masked partial-product register and clean helper
 a=list(range(2*w+k,2*w+2*k));h=2*w+2*k
 for j in range(w):
  for i in range(min(w,k-j)):qc.ccx(i,w+j,a[i+j])
  qc.compose(CDKMRippleCarryAdder(k,kind='fixed'),a+list(range(2*w,2*w+k))+[h],inplace=True)
  for i in range(min(w,k-j)):qc.ccx(i,w+j,a[i+j])
 return qc
# Trim each shifted addition to its active suffix; recycle the same mask and carry helper.
def stitched(w,k):
 qc=QuantumCircuit(3*w+k+1 if k<=w else 2*w+2*k+1)
 # mask register sized to k, but only active suffix used per row
 a=list(range(2*w+k,2*w+2*k));h=2*w+2*k
 for j in range(w):
  n=k-j
  for i in range(min(w,n)):qc.ccx(i,w+j,a[i])
  qc.compose(CDKMRippleCarryAdder(n,kind='fixed'),a[:n]+list(range(2*w+j,2*w+k))+[h],inplace=True)
  for i in range(min(w,n)):qc.ccx(i,w+j,a[i])
 return qc
def flat(c):
 out=QuantumCircuit(c.num_qubits)
 for item in c.data:
  ids=[c.find_bit(q).index for q in item.qubits];op=item.operation
  if op.name in ('x','cx','ccx') or op.name.startswith('mcx'):out.append(op,ids)
  else:out.compose(flat(op.definition),ids,inplace=True)
 return out
import numpy as np
# Prepare q=N/p modulo 2**w coherently by triangular bit solving.
# Prepare q using reversible Boolean triangular expressions, no scratch.
def prep(w,N,structured,n):
 qc=QuantumCircuit(n);qc.x(0);qc.x(w)
 for i in range(1,w):
  if structured and i==w-1:qc.x(i)
  else:qc.h(i)
 # truth table ANF of q bits as functions of p bits; exact but exponential, benchmark only.
 for j in range(1,w):
  a=[((N*pow(2*x+1,-1,1<<w))>>j)&1 for x in range(1<<(w-1))]
  for i in range(w-1):
   for x in range(len(a)):
    if x&(1<<i):a[x]^=a[x^(1<<i)]
  for x,v in enumerate(a):
   if v:
    c=[i+1 for i in range(w-1) if x&(1<<i)]
    if not c:qc.x(w+j)
    elif len(c)==1:qc.cx(c[0],w+j)
    else:qc.mcx(c,w+j)
 return qc
def phase_oracle(w,N,end,n):
 mul=stitched(w,w+end);qc=QuantumCircuit(n);qc.compose(mul,range(mul.num_qubits),inplace=True)
 bits=list(range(3*w,3*w+end))
 for b in bits:
  if not (N>>(b-2*w))&1:qc.x(b)
 qc.h(bits[-1]);qc.mcx(bits[:-1],bits[-1]) if len(bits)>1 else qc.x(bits[-1]);qc.h(bits[-1])
 for b in bits:
  if not (N>>(b-2*w))&1:qc.x(b)
 qc.compose(mul.inverse(),range(mul.num_qubits),inplace=True)
 return qc
def cost(q):
 t=transpile(q,basis_gates=['rz','sx','x','cx'],optimization_level=1)
 return int(t.count_ops().get('cx',0)),t.depth()

import random,math
def poly_prep(w,N,structured,n):
 qc=QuantumCircuit(n);qc.x(0);qc.x(w)
 for i in range(1,w):
  if structured and i==w-1:qc.x(i)
  else:qc.h(i)
 t=list(range(2*w,3*w));a=list(range(3*w,4*w));h=4*w
 for i in range(w):qc.cx(i,t[i])
 for j in range(1,w):
  qc.cx(t[j],w+j)
  if (N>>j)&1:qc.x(w+j)
  for i in range(w-j):qc.ccx(i,w+j,a[i])
  if w-j==1:qc.cx(a[0],t[j])
  else:qc.compose(CDKMRippleCarryAdder(w-j,kind='fixed'),a[:w-j]+t[j:]+[h],inplace=True)
  for i in range(w-j):qc.ccx(i,w+j,a[i])
 # inverse multiplication on same accumulator using suffix additions
 for j in reversed(range(w)):
  for i in range(w-j):qc.ccx(i,w+j,a[i])
  if w-j==1:qc.cx(a[0],t[j])
  else:qc.compose(CDKMRippleCarryAdder(w-j,kind='fixed').inverse(),a[:w-j]+t[j:]+[h],inplace=True)
  for i in range(w-j):qc.ccx(i,w+j,a[i])
 return qc
def primes(w):
 return [p for p in range((1<<(w-1))+1,1<<w,2) if all(p%d for d in range(3,math.isqrt(p)+1,2))]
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


from functools import lru_cache
# Fused initialization: solve q from low accumulator bits while retaining
# the entire product. This avoids clearing the partial product and rebuilding it.
def fused(w,N,n):
 qc=QuantumCircuit(n);qc.x(0);qc.x(w);qc.x(w-1)
 for i in range(1,w-1):qc.h(i)
 t=list(range(2*w,4*w));a=list(range(4*w,6*w));h=6*w
 for i in range(w):qc.cx(i,t[i])
 for j in range(1,w):
  qc.cx(t[j],w+j)
  if (N>>j)&1:qc.x(w+j)
  m=2*w-j
  for i in range(w):qc.ccx(i,w+j,a[i])
  qc.compose(CDKMRippleCarryAdder(m,kind='fixed'),a[:m]+t[j:]+[h],inplace=True)
  for i in range(w):qc.ccx(i,w+j,a[i])
 return qc
def mark(n,bits,N,offset):
 qc=QuantumCircuit(n)
 for b in bits:
  if not (N>>(b-offset))&1:qc.x(b)
 qc.h(bits[-1])
 if len(bits)>1:qc.mcx(bits[:-1],bits[-1])
 else:qc.x(bits[-1])
 qc.h(bits[-1])
 for b in bits:
  if not (N>>(b-offset))&1:qc.x(b)
 return qc


# CABR first-shot frontier: equal gate budgets and exact observed confidence.
for w in (16,20,22,24):
 tr,te=sample(w,19127+w);n=6*w+1;N=((1<<w)-1)*((1<<w)-3)
 pc=cost(fused(w,N,n))[0];zc=cost(mark(n,list(range(1,w-1)),0,0))[0]
 oc={e:cost(mark(n,list(range(3*w,3*w+e)),N,2*w))[0] for e in range(1,w+1)}
 def total(s):
  c=pc
  for e,r in s:c=(2*r+1)*c+r*(oc[e]+zc)
  return c
 def evaluate(a,s):
  for e,r in s:a=apply(a,e,r,np.pi,np.pi)
  return abs(a[:,-1])**2
 theta=np.arcsin(np.sqrt(2/(1<<(w-2))));gs=np.arange(round(np.pi/(4*theta))+1);gp=np.sin((2*gs+1)*theta)**2;gc=pc+gs*(oc[w]+2*pc+zc)
 rng=random.Random(917+w);candidates=[]
 for _ in range(12000):
  e=0;s=[]
  while e<w:
   e=min(w,e+rng.randint(2,12));s.append((e,rng.randint(1,5)))
  candidates.append(s)
 candidates.append({16:[(10,1),(15,2),(16,4)],20:[(9,1),(16,3),(19,1),(20,4)],22:[(10,2),(16,2),(21,2),(22,4)],24:[(9,1),(16,4),(21,4),(24,4)]}[w])
 ranked=[]
 for s in candidates:
  c=total(s)
  if c>1.5*gc[-1]:continue
  p=evaluate(tr,s);ranked.append((s,c,float(p.mean()),float(p.min())))
 for target in (.95,.99,.999,.9999):
  eligible=np.where(gp>=target)[0]
  if not len(eligible):continue
  g=int(eligible[0]);budget=int(gc[g])
  for objective in ('mean','worst'):
   feasible=[x for x in ranked if x[1]<=budget]
   if not feasible:continue
   s,c,_,_=max(feasible,key=lambda x:(x[2 if objective=='mean' else 3],-x[1]))
   p=evaluate(te,s);actual=np.where(gp>=p.mean())[0]
   print(json.dumps(dict(width=w,target=target,objective=objective,budget=budget,cci_cx=c,cci_mean=float(p.mean()),cci_min=float(p.min()),cci_failure=float(1-p.mean()),grover_success=float(gp[g]),grover_failure=float(1-gp[g]),grover_matched_mean_cx=int(gc[actual[0]]) if len(actual) else None,schedule=s,heldout=len(p))),flush=True)
