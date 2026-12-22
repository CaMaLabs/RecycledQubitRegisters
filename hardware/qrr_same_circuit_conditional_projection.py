#!/usr/bin/env python3
"""Same-circuit conditional projection: y=m*x+b (mod 8).
Prepare entangled arithmetic registers, measure b/y midway, then m/x.
All shots (including rejected outcomes) are counted. No speedup claimed.
"""
import argparse
import json
from collections import Counter

def add_pow(qc, controls, target, shift):
    """Conditionally add 2**shift to target, modulo 2**len(target)."""
    for j in range(len(target)-1, shift, -1):
        qc.mcx(list(controls)+list(target[shift:j]), target[j])
    qc.mcx(list(controls), target[shift])

def build():
    from qiskit import QuantumRegister, ClassicalRegister, QuantumCircuit
    m=QuantumRegister(2,'m')
    x=QuantumRegister(2,'x')
    b=QuantumRegister(1,'b')
    y=QuantumRegister(3,'y')
    out=ClassicalRegister(8,'out')
    qc=QuantumCircuit(m,x,b,y,out)
    for reg in (m,x,b):
        qc.h(reg)
    for i in range(2):
        for j in range(2):
            add_pow(qc,[m[i],x[j]],y,i+j)
    add_pow(qc,[b[0]],y,0)
    qc.barrier()
    qc.measure(b[0],out[0])
    qc.measure(y,[out[1],out[2],out[3]])
    qc.barrier()
    qc.measure(m,[out[4],out[5]])
    qc.measure(x,[out[6],out[7]])
    return qc

def decode(key):
    k=int(key.replace(' ',''),2)
    return (k&1,(k>>1)&7,(k>>4)&3,(k>>6)&3)

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--shots',type=int,default=4096)
    p.add_argument('--b',type=int,choices=[0,1],default=1)
    p.add_argument('--y',type=int,choices=range(8),default=3)
    p.add_argument('--seed',type=int,default=20261221)
    a=p.parse_args()
    from qiskit_aer import AerSimulator
    qc=build()
    counts=AerSimulator(seed_simulator=a.seed).run(qc,shots=a.shots).result().get_counts()
    accepted=Counter()
    mismatch=0
    b_selected=0
    for key,n in counts.items():
        b,y,m,x=decode(key)
        mismatch+=n*(y!=(m*x+b)%8)
        if b==a.b:
            b_selected+=n
            if y==a.y:
                accepted[(m,x)]+=n
    expected=[(m,x) for m in range(4) for x in range(4)
              if (m*x+a.b)%8==a.y]
    assert mismatch==0, f'arithmetic mismatches={mismatch}'
    assert all(pair in expected for pair in accepted)
    selected=sum(accepted.values())
    result=dict(event='same_circuit_conditional_projection',
                equation='y=m*x+b mod 8', shots=a.shots,
                condition={'b':a.b,'y':a.y},
                b_selected_shots=b_selected, selected_shots=selected,
                selected_probability=selected/a.shots,
                expected_probability=len(expected)/32,
                expected_pairs=[list(t) for t in expected],
                recovered_pairs=[{'m':m,'x':x,'shots':n}
                                 for (m,x),n in sorted(accepted.items())],
                arithmetic_mismatch_shots=mismatch,
                same_circuit_mid_measurements=True,
                quantum_speedup_claimed=False,
                qubits=qc.num_qubits,depth=qc.depth())
    print(json.dumps(result,sort_keys=True))
    assert selected>0, 'No selected shots: increase --shots'
    assert set(accepted)==set(expected), 'Not all expected pairs sampled'

if __name__=='__main__':
    main()
