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



from scipy.optimize import minimize
from qiskit import QuantumCircuit
def phase_mark(n,bits,N,offset,angle):
 if abs(angle-np.pi)<1e-9:return mark(n,bits,N,offset)
 qc=QuantumCircuit(n)
 for b in bits:
  if not (N>>(b-offset))&1:qc.x(b)
 if len(bits)>1:qc.mcp(angle,bits[:-1],bits[-1])
 else:qc.p(angle,bits[0])
 for b in bits:
  if not (N>>(b-offset))&1:qc.x(b)
 return qc
def flag_phase(n,bits,N,offset,angle,flag):
 qc=QuantumCircuit(n)
 for b in bits:
  if not (N>>(b-offset))&1:qc.x(b)
 if len(bits)==1:qc.cx(bits[0],flag)
 else:qc.mcx(bits,flag)
 qc.p(angle,flag)
 if len(bits)==1:qc.cx(bits[0],flag)
 else:qc.mcx(bits,flag)
 for b in bits:
  if not (N>>(b-offset))&1:qc.x(b)
 return qc



# A partial inverse of fused preparation: changing p bit b leaves q bits < b
# invariant, but their product contributions must still be updated.
# Compare exact conjugation B X_b B^-1 with a suffix recomputation construction.
from qiskit.quantum_info import Statevector
def row(qc,w,j,inverse=False):
 a=list(range(4*w,6*w));t=list(range(2*w,4*w));h=6*w
 m=2*w-j
 for i in range(w):qc.ccx(i,w+j,a[i])
 ad=CDKMRippleCarryAdder(m,kind='fixed')
 qc.compose(ad.inverse() if inverse else ad,a[:m]+t[j:]+[h],inplace=True)
 for i in range(w):qc.ccx(i,w+j,a[i])
def suffix(w,N,b,angle):
 qc=QuantumCircuit(6*w+1)
 for j in reversed(range(b,w)):
  row(qc,w,j,True);qc.cx(2*w+j,w+j)
  if N>>j&1:qc.x(w+j)
 # subtract old low-row contributions, rotate p, add new contributions.
 # Low q bits are unchanged, so only the toggled p bit contributes a delta.
 # Controlled subtraction/addition of q_low shifted by b.
 def delta(inverse):
  a=list(range(4*w,6*w));t=list(range(2*w+b,4*w));m=2*w-b
  for j in range(b):qc.ccx(b,w+j,a[j])
  ad=CDKMRippleCarryAdder(m,kind='fixed')
  qc.compose(ad.inverse() if inverse else ad,a[:m]+t+[6*w],inplace=True)
  for j in range(b):qc.ccx(b,w+j,a[j])
 delta(True);qc.rx(angle,b);delta(False)
 for j in range(b,w):
  qc.cx(2*w+j,w+j)
  if N>>j&1:qc.x(w+j)
  row(qc,w,j)
 return qc
def B(w,N):
 q=fused(w,N,6*w+1)
 out=QuantumCircuit(q.num_qubits)
 # remove only initial Hadamards, retaining fixed bit initialization
 for item in q.data:
  if item.operation.name!='h':out.append(item.operation,[q.find_bit(i).index for i in item.qubits])
 return out
def reference(w,N,b,angle):
 q=QuantumCircuit(6*w+1);a=B(w,N);q.compose(a.inverse(),inplace=True);q.rx(angle,b);q.compose(a,inplace=True);return q
# Test arbitrary superpositions of encoded candidate states via sparse basis
# propagation through classical reversible gates, splitting only at RX.
def sparse(q,states):
 for item in q.data:
  op=item.operation;ids=[q.find_bit(i).index for i in item.qubits]
  if op.name=='rx':
   z={};c=np.cos(float(op.params[0])/2);s=-1j*np.sin(float(op.params[0])/2)
   for x,v in states.items():
    z[x]=z.get(x,0)+c*v;y=x^(1<<ids[0]);z[y]=z.get(y,0)+s*v
   states=z
  else:
   if op.name not in ('x','cx','ccx') and not op.name.startswith('mcx'):raise ValueError(op.name)
   states={(x^(1<<ids[-1]) if all(x>>i&1 for i in ids[:-1]) else x):v for x,v in states.items()}
 return states
def encoded(w,N,p):
 q=N*pow(p,-1,1<<w)%(1<<w)
 return p|(q<<w)|((p*q)<<(2*w))

from sympy import primerange
from itertools import combinations
def data(w,N):
 p=np.arange((1<<(w-1))+1,1<<w,2,dtype=np.int64)
 q=np.array([N*pow(int(x),-1,1<<w)%(1<<w) for x in p])
 r=(p*q-N)//(1<<w)
 return r,r==0
def mixer(w,masks,beta):
 qc=QuantumCircuit(w-2)
 for mask in masks:
  ids=[i for i in range(w-2) if mask>>i&1]
  for i in ids[:-1]:qc.cx(ids[-1],i)
  qc.rx(2*beta,ids[-1])
  for i in reversed(ids[:-1]):qc.cx(ids[-1],i)
 return qc
def evaluate(d,masks,x):
 r,g=d;a=np.ones(len(r),complex)/np.sqrt(len(r));idx=np.arange(len(r))
 for gamma,beta in np.reshape(x,(-1,2)):
  a*=np.exp(1j*gamma*((r&3)==0))
  for m in masks:a=np.cos(beta)*a-1j*np.sin(beta)*a[idx^m]
 assert abs(np.vdot(a,a)-1)<1e-8
 return float(np.sum(abs(a[g])**2))
def amplified(p,k):
 return np.sin((2*k+1)*np.arcsin(np.sqrt(np.clip(p,0,1))))**2


# Decode shared suffix, remove all affected low-row contributions,
# rotate arbitrary masks on the decoded p suffix, then reconstruct once.
def shared(w,N,masks,beta):
 bits=sorted({i+1 for m in masks for i in range(w-2) if m>>i&1});b=min(bits)
 qc=QuantumCircuit(6*w+1)
 for j in reversed(range(b,w)):
  row(qc,w,j,True);qc.cx(2*w+j,w+j)
  if N>>j&1:qc.x(w+j)
 def delta(inverse):
  for i in bits:
   a=list(range(4*w,6*w));t=list(range(2*w+i,4*w));m=2*w-i
   for j in range(b):qc.ccx(i,w+j,a[j])
   ad=CDKMRippleCarryAdder(m,kind='fixed')
   qc.compose(ad.inverse() if inverse else ad,a[:m]+t+[6*w],inplace=True)
   for j in range(b):qc.ccx(i,w+j,a[j])
 delta(True)
 qc.compose(mixer(w,masks,beta),list(range(1,w-1)),inplace=True)
 delta(False)
 for j in range(b,w):
  qc.cx(2*w+j,w+j)
  if N>>j&1:qc.x(w+j)
  row(qc,w,j)
 return qc
def flatten(q):
 out=QuantumCircuit(q.num_qubits)
 for item in q.data:
  ids=[q.find_bit(i).index for i in item.qubits]
  if item.operation.name in ('x','cx','ccx','rx') or item.operation.name.startswith('mcx'):out.append(item.operation,ids)
  else:out.compose(flatten(item.operation.definition),ids,inplace=True)
 return out

# Cancel adjacent B/B† around encoded mixers in A† and A.
# Reflection about B U |+> is B U D U† B†, with U containing
# a diagonal prefix phase and a mixer. The mixer commutes with D
# (uniform-state projector) but not with the prefix phase.
# Test exact conjugation and alternative reflection in decoded space.
def raw_mixer(w,masks,beta,n):
 q=QuantumCircuit(n);q.compose(mixer(w,masks,beta),list(range(1,w-1)),inplace=True);return q
def diffusion(w,n):
 q=QuantumCircuit(n);ids=list(range(1,w-1));q.h(ids);q.x(ids)
 q.h(ids[-1]);q.mcx(ids[:-1],ids[-1]);q.h(ids[-1])
 q.x(ids);q.h(ids);return q
def prep_layer(w,N,masks,g,b):
 n=6*w+1;q=fused(w,N,n)
 q.compose(phase_mark(n,list(range(3*w,3*w+2)),N,2*w,g),inplace=True)
 q.compose(shared(w,N,masks,b),inplace=True);return q
def reflection(w,N,masks,g,b,optimized):
 n=6*w+1;q=QuantumCircuit(n);bb=B(w,N)
 ph=phase_mark(n,list(range(3*w,3*w+2)),N,2*w,g)
 if not optimized:
  A=prep_layer(w,N,masks,g,b)
  q.compose(A.inverse(),inplace=True)
  q.compose(mark(n,list(range(1,w-1)),0,0),inplace=True)
  q.compose(A,inplace=True)
 else:
  # Decode only once at each end of the reflection. Conjugated
  # phase still needs arithmetic; compare compiler cancellation.
  q.compose(shared(w,N,masks,b).inverse(),inplace=True)
  q.compose(ph.inverse(),inplace=True)
  q.compose(bb.inverse(),inplace=True)
  q.compose(diffusion(w,n),inplace=True)
  q.compose(bb,inplace=True)
  q.compose(ph,inplace=True)
  q.compose(shared(w,N,masks,b),inplace=True)
 return q
# Alternative: carry-free decoded prefix phase via truncated fused B.
# Only low w+2 product bits needed, so compute q and partial product
# with shortened accumulator rows; no full product register.
def prefix_B(w,N,n):
 q=QuantumCircuit(n);q.x(0);q.x(w);q.x(w-1)
 k=w+2;t=list(range(2*w,2*w+k));a=list(range(4*w,6*w));h=6*w
 for i in range(w):q.cx(i,t[i])
 for j in range(1,w):
  q.cx(t[j],w+j)
  if N>>j&1:q.x(w+j)
  m=k-j
  for i in range(min(w,m)):q.ccx(i,w+j,a[i])
  q.compose(CDKMRippleCarryAdder(m,kind='fixed'),a[:m]+t[j:]+[h],inplace=True)
  for i in range(min(w,m)):q.ccx(i,w+j,a[i])
 return q
def decoded_reflection(w,N,masks,g,b):
 n=6*w+1;q=QuantumCircuit(n);bb=B(w,N);p=prefix_B(w,N,n)
 ph=phase_mark(n,list(range(3*w,3*w+2)),N,2*w,g)
 # decoded state: fixed p bits are zero because B includes their X.
 q.compose(bb.inverse(),inplace=True)
 q.compose(raw_mixer(w,masks,b,n).inverse(),inplace=True)
 q.compose(p,inplace=True);q.compose(ph.inverse(),inplace=True);q.compose(p.inverse(),inplace=True)
 q.compose(diffusion(w,n),inplace=True)
 q.compose(p,inplace=True);q.compose(ph,inplace=True);q.compose(p.inverse(),inplace=True)
 q.compose(raw_mixer(w,masks,b,n),inplace=True)
 q.compose(bb,inplace=True);return q
# Sparse complex simulator for phase gates, H and controlled phase.
def sim(q,a):
 for it in q.data:
  op=it.operation;ids=[q.find_bit(i).index for i in it.qubits];name=op.name
  if name in ('x','cx','ccx') or name.startswith('mcx'):
   a={x^((1<<ids[-1]) if all(x>>i&1 for i in ids[:-1]) else 0):v for x,v in a.items()}
  elif name in ('h','rx'):
   z={}
   for x,v in a.items():
    if name=='h':c=(-1 if x>>ids[0]&1 else 1)/np.sqrt(2);s=1/np.sqrt(2)
    else:c=np.cos(float(op.params[0])/2);s=-1j*np.sin(float(op.params[0])/2)
    z[x]=z.get(x,0)+c*v;y=x^(1<<ids[0]);z[y]=z.get(y,0)+s*v
   a=z
  elif name in ('p','cp','mcphase','mcp'):
   a={x:v*(np.exp(1j*float(op.params[0])) if all(x>>i&1 for i in ids) else 1) for x,v in a.items()}
  else:raise ValueError(name)
 return a
def expand(q):
 out=QuantumCircuit(q.num_qubits)
 for it in q.data:
  op=it.operation;ids=[q.find_bit(i).index for i in it.qubits]
  if op.name in ('x','cx','ccx','h','rx','p','cp','mcphase','mcp') or op.name.startswith('mcx'):out.append(op,ids)
  else:out.compose(expand(op.definition),ids,inplace=True)
 return out

import os
def orbit_prob(w,N,factors,masks,x):
 span={0}
 for m in masks:span|={v^m for v in span}
 offsets=np.array(sorted(span),dtype=np.int64);loc={v:i for i,v in enumerate(offsets.tolist())}
 perm=[np.array([loc[int(v)^m] for v in offsets]) for m in masks]
 seen=set();prob=0
 for p in factors:
  root=min(((p-(1<<(w-1))-1)//2)^int(v) for v in offsets)
  if root in seen:continue
  seen.add(root);ps=[(1<<(w-1))+1+2*(root^int(v)) for v in offsets]
  r=np.array([((p*(N*pow(p,-1,1<<w)%(1<<w))-N)//(1<<w)) for p in ps],dtype=np.int64)
  a=np.exp(1j*x[0]*((r&3)==0))/np.sqrt(1<<(w-2))
  for idx in perm:a=np.cos(x[1])*a-1j*np.sin(x[1])*a[idx]
  prob+=float(np.sum(abs(a[r==0])**2))
 return prob

# Independent small-register reflection audit, using arbitrary synthetic odd
# constants and full complex amplitudes rather than a factor-recovery score.
def audit_reflection():
    rng = np.random.default_rng(371)
    max_error = 0.0
    cases = 0
    for w, N in [(4, 101), (4, 137), (5, 301)]:
        n = 6*w+1
        ps = list(range((1<<(w-1))+1, 1<<w, 2))
        keys = [encoded(w,N,p) for p in ps]
        for masks in ([1], [1,2,3]):
            for gamma,beta in [(0.27,-0.41), (1.13,0.32)]:
                # Independent dense ideal reflection in the encoded subspace.
                phase = np.array([np.exp(1j*gamma) if
                    ((p*(N*pow(p,-1,1<<w)%(1<<w))-N)//(1<<w))%4==0
                    else 1 for p in ps])
                target = phase/np.sqrt(len(ps))
                idx = np.arange(len(ps))
                for mask in masks:
                    target = np.cos(beta)*target-1j*np.sin(beta)*target[idx^mask]
                vec = rng.normal(size=len(ps))+1j*rng.normal(size=len(ps))
                vec /= np.linalg.norm(vec)
                expected = vec-2*target*np.vdot(target,vec)
                for label, circuit in [
                    ('reference',reflection(w,N,masks,gamma,beta,False)),
                    ('decoded',decoded_reflection(w,N,masks,gamma,beta))]:
                    observed = sim(expand(circuit),dict(zip(keys,vec)))
                    actual = np.array([observed.get(k,0) for k in keys])
                    leakage = sum(abs(v)**2 for k,v in observed.items() if k not in keys)
                    err = float(np.linalg.norm(actual-expected))
                    max_error = max(max_error,err)
                    cases += 1
                    print(json.dumps(dict(audit='reflection',implementation=label,
                        width=w,N=N,error=err,leakage=float(leakage))),flush=True)
                    assert err < 1e-8 and leakage < 1e-12
    print(json.dumps(dict(audit='reflection_summary',cases=cases,
        max_error=max_error)),flush=True)

audit_reflection()

rng=np.random.default_rng(8217)
for w in (8,):
 for _ in range(8):
  f=rng.choice(list(primerange(1<<(w-1),1<<w)),2,replace=False).tolist();N=math.prod(f);ms=[1<<(w-3),1<<(w-4),(1<<(w-3))|(1<<(w-4))];x=rng.uniform(-np.pi,np.pi,2)
  assert abs(orbit_prob(w,N,f,ms,x)-evaluate(data(w,N),ms,x))<1e-10
from sympy import isprime
w=int(os.environ.get('WIDTH','24'));n=6*w+1
ps=[]
while len(ps)<96:
 p=int(rng.integers(1<<(w-1),1<<w))|1
 if p not in ps and isprime(p):ps.append(p)
def group(pool,k):
 return [rng.choice(pool,2,replace=False).tolist() for _ in range(k)]
tr=group(ps[:32],8);te=group(ps[32:],24)
N=math.prod(tr[0]);pc=cost(fused(w,N,n))[0]
full=cost(mark(n,list(range(3*w,4*w)),N,2*w))[0]
refl=cost(diffusion(w,n))[0];base_ref=cost(B(w,N).inverse().compose(diffusion(w,n)).compose(B(w,N)))[0]
p0=2/(1<<(w-2))
for frac in (.0625,.125,.25,.375):
 singles=[1<<i for i in range(w-2)][-max(1,int(np.ceil(frac*(w-2)))):]
 for overlap in (False,True):
  masks=singles+([a|b for a,b in zip(singles,singles[1:])] if overlap else [])
  def probs(fs,x):return np.array([orbit_prob(w,math.prod(f),f,masks,x) for f in fs])
  x=max([minimize(lambda x:-probs(tr,x).mean()/p0,rng.uniform(-np.pi,np.pi,2),method='L-BFGS-B',options={'maxiter':25}) for _ in range(3)],key=lambda f:-f.fun).x
  a=probs(tr,x);b=probs(te,x)
  rc=cost(reflection(w,N,masks,*x,False))[0];ac=cost(decoded_reflection(w,N,masks,*x))[0];prep_cost=cost(prep_layer(w,N,masks,*x))[0]
  for target in (.9,.99,.999):
   k=int(np.ceil((np.arcsin(np.sqrt(target))/np.arcsin(np.sqrt(p0))-1)/2))
   budget=pc+k*(base_ref+full)
   limit=max(0,(budget-prep_cost)//(min(rc,ac)+full))
   ks=np.arange(limit+1);scores=np.mean(amplified(a[None,:],ks[:,None]),axis=1);k=int(ks[np.argmax(scores)]);p=amplified(b,k)
   print(json.dumps(dict(width=w,fraction=frac,overlap=overlap,target=target,mean=float(p.mean()),minimum=float(p.min()),initial=float(b.mean()),cx=prep_cost+k*(min(rc,ac)+full),budget=budget,reference=rc,decoded=ac,rounds=k,heldout=len(te))),flush=True)
