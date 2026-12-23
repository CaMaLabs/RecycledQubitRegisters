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
for w in (14,16,18,20,22,24):
 n=stitched(w,2*w).num_qubits
 rng=random.Random(29173+w);ps=primes(w) if w<=16 else []
 if w>16:
  while len(ps)<256:
   v=rng.randrange((1<<(w-1))+1,1<<w,2)
   if v not in ps and all(v%d for d in range(3,math.isqrt(v)+1,2)):ps.append(v)
 rng.shuffle(ps)
 train=ps[:len(ps)//2];test=ps[len(ps)//2:]
 def cases(pool,count):
  return [math.prod(rng.sample(pool,2)) for _ in range(count)]
 # Reflection on free p bits only is valid on the invariant clean-input subspace.
 p_domain=np.arange((1<<(w-1))+1,1<<w,2,dtype=np.int64)
 inv=p_domain.copy()
 for _ in range(5):inv=(inv*(2-p_domain*inv))&((1<<w)-1)
 domain=(p_domain,inv)
 free=list(range(1,w-1));z=QuantumCircuit(n);z.x(free);z.h(free[-1]);z.mcx(free[:-1],free[-1]);z.h(free[-1]);z.x(free);zc,zd=cost(z)
 oc={e:cost(phase_oracle(w,0,e,n))[0] for e in range(2,w+1)}
 from functools import lru_cache
 @lru_cache(None)
 def prep_cost(N):return cost(poly_prep(w,N,True,n))[0]
 @lru_cache(None)
 def evaluate(N,step,rounds):
  p,r_inverse=domain
  q=(np.int64(N)*r_inverse)&((1<<w)-1)
  r=(p*q-N)//(1<<w);good=r==0;M=len(p);assert good.sum()==2
  a=np.ones(M)/np.sqrt(M);pc=prep_cost(N);c=pc
  for e in list(range(step,w,step))+[w]:
   prev=a.copy()
   for _ in range(rounds):
    a*=np.where((r&((1<<e)-1))==0,-1,1);a=2*prev*np.sum(prev*a)-a
   c=(2*rounds+1)*c+rounds*(oc[e]+zc)
  theta=np.arcsin(np.sqrt(2/M));g=min(range(round(np.pi/(4*theta))+1),key=lambda g:(pc+g*(oc[w]+2*pc+zc))/max(float(np.sin((2*g+1)*theta)**2),1e-15));gp=float(np.sin((2*g+1)*theta)**2);gc=pc+g*(oc[w]+2*pc+zc)
  prob=float(np.sum(a[good]**2))
  candidates=np.arange(round(np.pi/(4*theta))+1)
  probs=np.sin((2*candidates+1)*theta)**2
  eligible=candidates[probs>=prob-1e-12]
  matched=int(eligible[0]) if len(eligible) else -1
  matched_cost=pc+matched*(oc[w]+2*pc+zc) if matched>=0 else None
  return prob,c,gp,gc,matched_cost
 # verify polynomial preparation on basis states by replacing H with identity and setting p bits.
 N=math.prod(test[:2]);A=poly_prep(w,N,True,n);B=QuantumCircuit(n)
 for item in A.data:
  if item.operation.name!='h':B.append(item.operation,[A.find_bit(q).index for q in item.qubits])
 d=flat(B)
 for p in rng.sample(list(range((1<<(w-1))+1,1<<w,2)),min(32,1<<(w-2))):
  assert simulate_basis(d,p^1^(1<<(w-1)))==p|((N*pow(p,-1,1<<w)%(1<<w))<<w)
 tr=cases(train,3 if w>=22 else 6);te=cases(test,8 if w>=22 else 24)
 # Cache preparation costs per instance to avoid repeated compilation.
 from functools import lru_cache
 original=poly_prep
 # evaluate cost via cached circuit preparation cost below
 configs=[(s,r) for s in ((6,7,8,10) if w>=22 else (4,5,6,7,8,10)) for r in (1,2) if s<=w]
 for step,rounds in configs:
  vals=[evaluate(N,step,rounds) for N in tr]
  print(json.dumps(dict(width=w,split="train",step=step,rounds=rounds,success=float(np.mean([v[0] for v in vals])),relative_expected_cost=float(np.mean([v[1]/max(v[0],1e-15)/(v[3]/v[2]) for v in vals])))),flush=True)
 # select by training expected cost, penalize low recovery
 best=min(configs,key=lambda sr: (max(0,.95-np.mean([evaluate(N,*sr)[0] for N in tr])),sum(v[1]/max(v[0],1e-15) for v in [evaluate(N,*sr) for N in tr])))
 vals=[evaluate(N,*best) for N in te]
 print(json.dumps(dict(width=w,split="heldout",step=best[0],rounds=best[1],cases=len(vals),success=float(np.mean([v[0] for v in vals])),min_success=min(v[0] for v in vals),grover_success=float(np.mean([v[2] for v in vals])),cci_cx=float(np.mean([v[1] for v in vals])),grover_cx=float(np.mean([v[3] for v in vals])),reflection_cx=zc,relative_expected_cost=float(np.mean([v[1]/max(v[0],1e-15)/(v[3]/v[2]) for v in vals])),prep_verified=True,matched_grover_cx=float(np.mean([v[4] for v in vals if v[4] is not None])) if any(v[4] is not None for v in vals) else None,matched_cases=sum(v[4] is not None for v in vals))),flush=True)
