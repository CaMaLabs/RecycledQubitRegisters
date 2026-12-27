"""Sparse exact logical-circuit audit, independent of grouped CCI evolution.

No dense 49-qubit allocation: each gate acts on an explicit dictionary of
nonzero computational-basis amplitudes. No rank or bond-dimension cap.
"""
import json,math
from collections import defaultdict
import numpy as np
from qiskit.quantum_info import Operator
import qrr_cci_winning_reintegration as e
EPS=1e-13
def sparse(q):
    st={0:1+0j};peak=1;gates=0
    def apply(c,wire):
        nonlocal st,peak,gates
        if c.global_phase:
            phase=np.exp(1j*float(c.global_phase));st={k:a*phase for k,a in st.items()}
        for item in c.data:
            op=item.operation;ids=[wire[c.find_bit(b).index] for b in item.qubits]
            name=op.name
            if name=="barrier":continue
            if name=="x" or name in ("cx","ccx") or name.startswith("mcx"):
                controls=ids[:-1];t=1<<ids[-1];ctrl=sum(1<<i for i in controls)
                raw=getattr(op,"ctrl_state",None);want=ctrl if raw is None else sum(1<<i for j,i in enumerate(controls) if raw>>j&1)
                st={k^t if k&ctrl==want else k:a for k,a in st.items()}
                gates+=1
            elif len(ids)<=3:
                m=Operator(op).data;mask=sum(1<<i for i in ids)
                out=defaultdict(complex)
                states=[[ (j,complex(m[j,i])) for j in range(len(m)) if abs(m[j,i])>EPS] for i in range(len(m))]
                for k,a in st.items():
                    i=sum(((k>>b)&1)<<j for j,b in enumerate(ids))
                    for j,v in states[i]:
                        z=(k&~mask)|sum(((j>>t)&1)<<b for t,b in enumerate(ids))
                        out[z]+=a*v
                st={k:a for k,a in out.items() if abs(a)>EPS};gates+=1
            elif op.definition is not None:
                apply(op.definition,ids)
            else:raise RuntimeError((name,ids))
            peak=max(peak,len(st))
    apply(q,list(range(q.num_qubits)))
    assert abs(sum(abs(x)**2 for x in st.values())-1)<1e-8
    return st,peak,gates
def audit(w,N,s,arm):
    p,q,r,_=e.domain(w,N)
    a=np.ones(len(p))/np.sqrt(len(p))
    for end,rounds in s:
        prev=a.copy()
        for _ in range(rounds):
            a*=np.where((r&((1<<end)-1))==0,-1,1)
            a=2*prev*np.dot(prev,a)-a
    circuit=e.assemble(w,N,arm,s)
    st,peak,gates=sparse(circuit)
    expected={int(x)|(int(y)<<w)|((int(x*y)<<(2*w)) if arm.startswith("cabr") else 0):complex(v) for x,y,v in zip(p,q,a) if abs(v)>EPS}
    overlap=sum(np.conj(v)*st.get(k,0) for k,v in expected.items())
    assert abs(abs(overlap)-1)<1e-8
    phase=overlap/abs(overlap)
    error=max(abs(st.get(k,0)-phase*expected.get(k,0)) for k in set(st)|set(expected))
    assert error<1e-8
    print(json.dumps(dict(kind="exact_sparse_amplitudes",width=w,N=N,arm=arm,schedule=s,success=float(sum(a[r==0]**2)),max_global_phase_aligned_error=float(error),overlap_fidelity=float(abs(overlap)**2),peak_nonzero_amplitudes=peak,gates_executed=gates,workspace_verified_clean=True,cached_product_verified=arm.startswith("cabr"),simulator_only=True)),flush=True)
if __name__=="__main__":
    for w,N in ((4,143),(4,195),(5,899),(8,40301)):
        s=((w//2,1),(w,1))
        for arm in e.ARMS:audit(w,N,s,arm)
