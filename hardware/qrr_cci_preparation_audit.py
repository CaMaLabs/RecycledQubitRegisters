"""Diagnostic of the existing CCI toy preparation, with independent arithmetic checks."""
import json
import numpy as np
from qiskit.quantum_info import Statevector
from qrr_coherent_carry_conditioned_factors import prepare_circuit,build

def audit(N,w):
    A=prepare_circuit(N,w)
    n=w-1
    state=Statevector.from_instruction(A)
    amplitudes=np.asarray(state.data)
    support=np.flatnonzero(abs(amplitudes)>1e-10)
    mask=(1<<n)-1
    pairs=[]
    for idx in support:
        p=1+2*(int(idx)&mask)
        q=1+2*((int(idx)>>n)&mask)
        assert idx>>(2*n)==0, 'dirty scratch'
        assert p*q%(1<<w)==N%(1<<w), 'incorrect carry constraint'
        pairs.append((p,q))
    assert len(pairs)==1<<n
    assert len({p for p,q in pairs})==1<<n
    assert np.allclose(amplitudes[support],1/np.sqrt(1<<n),atol=1e-10)
    back=state.evolve(A.inverse())
    assert np.allclose(back.data,np.eye(1,len(amplitudes),0).ravel(),atol=1e-10)
    print(json.dumps(dict(event='cci_preparation_audit',N=N,width=w,coherent_support=len(pairs),
        clean_scratch=True,uniform_phase=True,roundtrip=True,preparation_qubits=A.num_qubits,
        preparation_depth=A.depth(),preparation_ops=dict(A.count_ops()))),flush=True)
    for rounds in (0,1):
        qc=build(N,w,rounds).remove_final_measurements(inplace=False)
        probs=Statevector.from_instruction(qc).probabilities()
        p_success=0.;invalid=0.;dirty=0.
        for idx,prob in enumerate(probs):
            p=1+2*(idx&mask);q=1+2*((idx>>n)&mask)
            if p*q==N:p_success+=prob
            if p*q%(1<<w)!=N%(1<<w):invalid+=prob
            if (idx>>(2*n))&((1<<(w+1))-1):dirty+=prob
        assert invalid<1e-10 and dirty<1e-10
        print(json.dumps(dict(event='cci_existing_circuit_exact_audit',N=N,width=w,rounds=rounds,
            success_probability=float(p_success),invalid_low_product_probability=float(invalid),
            dirty_work_probability=float(dirty),qubits=qc.num_qubits,depth=qc.depth(),
            simulator='ideal_statevector',postselection=False)),flush=True)

if __name__=='__main__':
    for N,w in [(143,4),(209,5)]:
        audit(N,w)
