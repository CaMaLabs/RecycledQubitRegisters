"""Independent quantum-state check of the existing generic stitched adder.
No factor search: compares addition and inverse on reference-entangled inputs.
"""
import json
import numpy as np
from qiskit import QuantumCircuit
from qiskit.quantum_info import Statevector
from qrr_stitched_arithmetic_audit import circuit,expected

def audit(w,block):
    n,gates=circuit(w,block)
    # Entangle the retained reference with the operands and introduce complex
    # phases across an input that exercises carries and a nonzero output.
    prep=QuantumCircuit(n+1)
    prep.h(n)
    prep.cx(n,0)
    prep.cx(n,w)
    for i in range(1,w):
        prep.h(i)
        prep.s(i)
        prep.h(w+i)
    prep.x(2*w)
    prep.h(2*w+1)
    state=Statevector.from_instruction(prep)
    adder=QuantumCircuit(n+1)
    for gate in gates:
        if len(gate)==2:adder.cx(*gate)
        elif len(gate)==3:adder.ccx(*gate)
        else:raise ValueError(gate)
    observed=state.evolve(adder)
    target=np.zeros_like(state.data)
    for x in np.flatnonzero(abs(state.data)>1e-12):
        target[(int(x)>>n<<n)|expected(w,int(x)&((1<<n)-1))]=state.data[x]
    err=float(np.linalg.norm(observed.data-target))
    assert err<1e-9
    restored=float(np.linalg.norm(observed.evolve(adder.inverse()).data-state.data))
    assert restored<1e-9
    dirty=float(sum(abs(v)**2 for x,v in enumerate(observed.data) if (x>>(3*w))&((1<<(n-3*w))-1)))
    assert dirty<1e-12
    print(json.dumps(dict(audit='GSC_stitched_adder_quantum_reference',width=w,block=block,
        qubits=n+1,reference_qubits=1,input_support=int(np.count_nonzero(abs(state.data)>1e-12)),
        state_error=err,inverse_error=restored,dirty_work_probability=dirty,
        depth=adder.depth(),operations=dict(adder.count_ops()),simulator='ideal_statevector')),flush=True)

if __name__=='__main__':
    for w,block in [(3,1),(3,2),(3,3),(4,2),(4,4)]:
        audit(w,block)
