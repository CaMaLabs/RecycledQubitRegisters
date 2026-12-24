"""Diagnose boundary dephasing of the existing two small CCI circuits.
No new search, preparation, or amplification method. Exact statistical mixtures.
"""
import json
import numpy as np
from qiskit import QuantumCircuit
from qiskit.quantum_info import Statevector
from qrr_coherent_carry_conditioned_factors import build,prepare_circuit

def segment(qc,begin,end):
    part=QuantumCircuit(qc.num_qubits)
    for inst in qc.data[begin:end]:
        part.append(inst.operation,[qc.find_bit(q).index for q in inst.qubits])
    return part

def audit(N,w):
    a=prepare_circuit(N,w)
    qc=build(N,w,1).remove_final_measurements(inplace=False)
    n=w-1;mask=(1<<n)-1
    # Preparation and the existing phase-oracle-to-reflection boundary.
    cuts={'after_preparation':len(a.data),
          'after_oracle':len(qc.data)-2*len(a.data)-2*a.num_qubits-1}
    indices=np.arange(1<<qc.num_qubits)
    p=1+2*(indices&mask);q=1+2*((indices>>n)&mask)
    success=p*q==N
    invalid=(p*q)%(1<<w)!=N%(1<<w)
    dirty=((indices>>(2*n))&((1<<(w+1))-1))!=0
    def metrics(state):
        probs=state.probabilities()
        return np.array([probs[success].sum(),probs[invalid].sum(),probs[dirty].sum()])
    ideal=Statevector.from_instruction(qc)
    base=metrics(ideal)
    assert base[1]<1e-10 and base[2]<1e-10
    for label,cut in cuts.items():
        before=Statevector.from_instruction(segment(qc,0,cut))
        rest=segment(qc,cut,len(qc.data))
        assert np.linalg.norm(before.evolve(rest).data-ideal.data)<1e-8
        for bit in list(range(2*n))+[2*n,2*n+1]:
            z=QuantumCircuit(qc.num_qubits);z.z(bit)
            changed=before.evolve(z).evolve(rest)
            m=metrics(changed)
            fidelity=float(abs(np.vdot(ideal.data,changed.data))**2)
            register='p' if bit<n else 'q' if bit<2*n else 'scratch' if bit==2*n else 'product'
            for probability in (.01,.1,.5):
                mixed=(1-probability)*base+probability*m
                print(json.dumps(dict(audit='CCI_boundary_dephasing',N=N,width=w,cut=label,
                    register=register,bit=bit,z_error_probability=probability,ideal_success=float(base[0]),
                    success_probability=float(mixed[0]),invalid_low_probability=float(mixed[1]),
                    dirty_work_probability=float(mixed[2]),state_fidelity=1-probability+probability*fidelity,
                    simulator='exact_statevector_mixture',postselection=False)),flush=True)

if __name__=='__main__':
    for N,w in [(143,4),(209,5)]:audit(N,w)
