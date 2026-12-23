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
for w,N in [(3,35),(4,143),(5,899),(6,2491)]:
 for end in sorted(set([2,min(4,w),w])):
  qc=oracle(w,0,end,N);k=w+end;checked=0
  for p in range(1,1<<w,2):
   q=N*pow(p,-1,1<<w)%(1<<w);x=p|(q<<w)
   y=simulate_basis(qc,x);expected=int(((p*q-N)//(1<<w))% (1<<end)==0)
   assert y==x|(expected<<(2*w+k))
   checked+=1
  t=transpile(qc,basis_gates=['rz','sx','x','cx'],optimization_level=1)
  print(json.dumps(dict(width=w,N=N,prefix=end,checked=checked,qubits=qc.num_qubits,cx=int(t.count_ops().get('cx',0)),depth=t.depth(),logical_gates=qc.size(),clean_workspace=True)),flush=True)
