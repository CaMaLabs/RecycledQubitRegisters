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
for w in (16,20,22,24):
 tr,te=sample(w,7612+w);n=stitched(w,2*w).num_qubits
 pc=cost(poly_prep(w,0,True,n))[0]
 @lru_cache(None)
 def phase_cost(e,angle,reflection=False):
  qc=QuantumCircuit(n)
  if reflection:
   bits=list(range(1,w-1));qc.x(bits)
  else:
   mul=stitched(w,w+e);qc.compose(mul,range(mul.num_qubits),inplace=True);bits=list(range(3*w,3*w+e));qc.x(bits)
  if len(bits)==1:qc.p(angle,bits[0])
  else:qc.mcp(angle,bits[:-1],bits[-1])
  qc.x(bits)
  if not reflection:qc.compose(mul.inverse(),range(mul.num_qubits),inplace=True)
  return cost(qc)[0]
 def total(schedule):
  c=pc
  for e,r,g,p in schedule:c=(2*r+1)*c+r*(phase_cost(e,g)+phase_cost(0,p,True))
  return c
 def eval_schedule(a,s):
  for e,r,g,p in s:a=apply(a,e,r,g,p)
  return abs(a[:,-1])**2
 candidates=[]
 for step in range(3,11):
  for adaptive in (False,True):
   candidates.append(train(tr,w,step,adaptive)[0])
 # retain earlier high-confidence schedules
 if w==20:candidates.append([(e,2,np.pi,np.pi) for e in (6,12,18,20)])
 if w==24:candidates.append([(e,3,np.pi,np.pi) for e in (7,14,21,24)])
 if w==22:candidates.append([(e,3,np.pi,np.pi) for e in (7,14,21)]+[(22,2,np.pi/2,np.pi/2)])
 # randomized nonuniform fixed-phase schedules, independent of heldout
 rng=random.Random(991+w)
 for _ in range(800):
  e=0;s=[]
  while e<w:
   e=min(w,e+rng.randint(3,9));s.append((e,rng.randint(1,4),np.pi,np.pi))
  candidates.append(s)
 ranked=[]
 for s in candidates:
  p=eval_schedule(tr,s);c=total(s);ranked.append((s,float(p.mean()),c))
 theta=np.arcsin(np.sqrt(2/(1<<(w-2))));gs=np.arange(round(np.pi/(4*theta))+1);gp=np.sin((2*gs+1)*theta)**2;gc=pc+gs*(phase_cost(w,np.pi)+2*pc+phase_cost(0,np.pi,True))
 for target in (.95,.99,.999):
  s,_,c=min(ranked,key=lambda x:(max(0,target-x[1]),x[2]/max(x[1],1e-15)))
  p=eval_schedule(te,s);eligible=np.where(gp>=target)[0];g=int(eligible[0]) if len(eligible) else -1
  opt=int(np.argmin(gc/np.maximum(gp,1e-15)))
  print(json.dumps(dict(width=w,target=target,success=float(p.mean()),minimum=float(p.min()),cx=c,grover_target_cx=int(gc[g]) if g>=0 else None,grover_target_success=float(gp[g]) if g>=0 else None,grover_expected_cost=float(gc[opt]/gp[opt]),schedule=s,heldout=len(p))),flush=True)
