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
for w,N in [(3,35),(4,143),(5,899),(6,2491),(8,40301),(10,1005973)]:
 for end in sorted(set([2,min(4,w),w])):
  k=w+end;old=multiply(w,k);new=ripple(w,k)
  # Decompose adder into reversible classical gates for exhaustive basis verification.
  d=new.decompose(reps=3)
  # use explicit MAJ/UMA decomposition without decomposing Toffoli into quantum rotations
  from qiskit.quantum_info import Statevector
  def flat(c):
   out=QuantumCircuit(c.num_qubits)
   for item in c.data:
    ids=[c.find_bit(q).index for q in item.qubits];op=item.operation
    if op.name in ('x','cx','ccx') or op.name.startswith('mcx'):out.append(op,ids)
    else:out.compose(flat(op.definition),ids,inplace=True)
   return out
  d=flat(new)
  for p in range(1,1<<w,2):
   q=N*pow(p,-1,1<<w)%(1<<w);x=p|(q<<w)
   assert simulate_basis(d,x)==x|((p*q%(1<<k))<<(2*w))
  t=transpile(new,basis_gates=['rz','sx','x','cx'],optimization_level=1)
  oldt=transpile(old,basis_gates=['rz','sx','x','cx'],optimization_level=1)
  print(json.dumps(dict(width=w,prefix=end,checked=1<<(w-1),ripple_cx=int(t.count_ops().get('cx',0)),increment_cx=int(oldt.count_ops().get('cx',0)),ripple_depth=t.depth(),increment_depth=oldt.depth(),ripple_qubits=new.num_qubits,increment_qubits=old.num_qubits,clean_helper=True)),flush=True)
