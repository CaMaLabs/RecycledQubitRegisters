import numpy as np
import json
from qiskit import QuantumCircuit
from qiskit.quantum_info import Statevector, partial_trace, entropy
from qrr_coherent_carry_conditioned_factors import prepare_circuit

def edges_for(m,kind):
    if kind=="none": return []
    if kind=="local": return [(i,i+1) for i in range(m-1)]
    if kind=="global": return [(0,i) for i in range(1,m)]
    if kind=="overlap": return [(i,i+1) for i in range(m-1)]+[(i,i+2) for i in range(m-2)]
    return [(i,i^(1<<k)) for k in range(m.bit_length()) for i in range(m) if i<(i^(1<<k))<m]

for N,w in [(143,4),(209,5),(899,5)]:
    m=w-1
    A=prepare_circuit(N,w)
    good=np.array([((1+2*(i&((1<<m)-1)))*(1+2*((i>>m)&((1<<m)-1)))==N for i in range(1<<A.num_qubits)])
    for kind in ["none","local","global","overlap","hierarchical"]:
        edges=edges_for(m,kind)
        for mode in ["phase_only","phase_mix"]:
            qc=QuantumCircuit(A.num_qubits)
            # Prepare candidate graph state before reversible quotient construction.
            # A starts with H on p, so cancel that layer before inserting graph operations.
            qc.h(range(m))
            for a,b in edges: qc.cz(a,b)
            if mode=="phase_mix": qc.h(range(m))
            qc.h(range(m))
            qc.compose(A,inplace=True)
            s=Statevector.from_instruction(qc)
            probs=s.probabilities()
            success=float(probs[good].sum())
            assert abs(probs.sum()-1)<1e-9
            low_bad=sum(float(v) for i,v in enumerate(probs) if ((1+2*(i&((1<<m)-1)))*(1+2*((i>>m)&((1<<m)-1)))-N)%(1<<w))
            assert low_bad<1e-9
            if mode=="phase_only": assert abs(success-2/(1<<m))<1e-9
            # Entropy of p register against q and scratch; scratch should be clean.
            e=float(entropy(partial_trace(s,list(range(m,A.num_qubits)))))
            print(json.dumps(dict(N=N,width=w,topology=kind,mode=mode,edges=edges,success=success,entropy_p=e,depth=qc.depth(),ops=dict(qc.count_ops()),low_constraint_error=low_bad)),flush=True)
