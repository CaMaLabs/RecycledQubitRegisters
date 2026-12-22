#!/usr/bin/env python3
"""Known-factor projection test, with entire product measured mid-circuit.

Public integer N, known divisor a, and register widths; NO unknown factor
in any gate construction. Prepare |a> tensor uniform odd |q>, compute the
FULL product via exact reversible ANF, measure all product bits in one
mid-circuit operation and then q. Conditional on product==N,
q==N/a with certainty for ideal reversible arithmetic.

This shows conditional *unique* recovery but NOT a factoring advantage:
classical divmod(N,a) requires one efficient division, while quantum
postselection needs 2^(qb-1) preparations on average.
"""
from __future__ import annotations
import argparse,json,math
from collections import Counter
from qiskit import QuantumCircuit,QuantumRegister,ClassicalRegister,transpile
from qiskit_aer import AerSimulator
from qrr_optimized_partial_projection_anf import WIDTHS,compute_low_product,factors

def prepare(N,a):
    pb,qb=WIDTHS[N]
    if a<1 or a%2!=1 or a.bit_length()>pb:raise ValueError("invalid known factor")
    m=pb+qb-2;w=pb+qb
    unknown=QuantumRegister(m,"unknown_factor_bits")
    product=QuantumRegister(w,"full_product")
    out_product=ClassicalRegister(w,"mid_product_measurement")
    out_factor=ClassicalRegister(qb-1,"remaining_factor_measurement")
    qc=QuantumCircuit(unknown,product,out_product,out_factor)
    for i in range(pb-1):
        if (a>>(i+1))&1:qc.x(unknown[i])
    for i in range(pb-1,m):qc.h(unknown[i])
    compute_low_product(qc,unknown,product,pb,qb)
    qc.measure(product,out_product)
    qc.measure(unknown[pb-1:],out_factor)
    return qc

def run(N,known,shots):
    qc=prepare(N,known)
    pb,qb=WIDTHS[N];m=pb+qb-2;w=pb+qb
    counts=AerSimulator(method="matrix_product_state",seed_simulator=20261222).run(
        transpile(qc,optimization_level=1),shots=shots).result().get_counts()
    accepted=0;correct=0;wrong=0;quantum_hist=Counter()
    for raw,count in counts.items():
        q_raw,product_raw=raw.split()
        product=int(product_raw,2)
        q=1+sum(((int(q_raw,2)>>i)&1)<<(i+1) for i in range(qb-1))
        if product!=known*q:wrong+=count
        if product==N:
            accepted+=count
            quantum_hist[str(q)]+=count
            correct+=count*(known*q==N)
    classical_q,remainder=divmod(N,known)
    expected=1/(1<<(qb-1)) if remainder==0 and classical_q%2 and classical_q.bit_length()<=qb else 0
    assert wrong==0 and correct==accepted
    assert abs(accepted/shots-expected)<6*math.sqrt(expected*(1-expected)/shots)+1/shots
    print(json.dumps(dict(event="known_factor_full_product_recovery",N=N,
        known_factor=known,unmeasured_factor_not_in_gate_construction=True,
        classical_division_result=[classical_q,remainder],
        classical_operations="one integer divmod",
        full_product_bits=w,qubits=qc.num_qubits,logical_depth=qc.depth(),
        logical_ops=dict(qc.count_ops()),shots=shots,accepted=accepted,
        correctly_recovered=correct,observed_recovered=dict(quantum_hist),
        per_preparation_success=accepted/shots,
        theoretical_acceptance=expected,
        expected_quantum_preparations_per_success=(1/expected if expected else None),
        postselection_was_counted=True,quantum_speedup_claimed=False)),flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--n",type=int,choices=(143,209),required=True)
    p.add_argument("--known",type=int,default=11)
    p.add_argument("--shots",type=int,default=2048)
    a=p.parse_args()
    run(a.n,a.known,a.shots)
