#!/usr/bin/env python3
"""Conditional quantum projection of entangled arithmetic registers.

Prepare |Psi> = (1/sqrt(M)) sum_{odd p,q} |p>|q>|p*q>
using REAL reversible, public multiplication gates.
Measure the product register FIRST (a quantum measurement that projects
the still-unmeasured factor registers), then use within-circuit
classical feedforward to mark product == public N, THEN measure p and q.
Postselect on the product register and read the factor distribution.

This is different from independent-fragment Grover filtering. No oracle
pre-marking or known factors used to prepare the quantum states.
Factoring requires successful product postselection, with probability
(# valid ordered factorizations)/(# candidate pairs). No quantum speedup.

All QPU access intentionally absent; Qiskit Aer simulator only.
"""
import argparse
import json
from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister, transpile
from qiskit_aer import AerSimulator
from qrr_carry_conditioned_scaling_n143_n209 import ops_for,apply_mult,factor

WIDTHS={35:(3,3),143:(4,4),209:(4,5)}
def make(N):
    pb,qb=WIDTHS[N]
    m=pb+qb-2
    w=pb+qb
    factors=QuantumRegister(m,"factors")
    product=QuantumRegister(w,"product")
    herald=QuantumRegister(1,"herald")
    output=ClassicalRegister(w,"measured_product")
    accepted=ClassicalRegister(1,"accepted")
    measurements=ClassicalRegister(m,"measured_factors")
    qc=QuantumCircuit(factors,product,herald,output,accepted,measurements)
    qc.h(factors)
    # Exact reversible multiplication computes correlations coherently.
    apply_mult(qc,factors,product,ops_for(pb,qb,w))
    qc.barrier()
    # This is an actual mid-circuit measurement. It collapses the joint
    # state, leaving only factor candidates matching this product.
    qc.measure(product,output)
    # Classical feedforward INSIDE THE SAME CIRCUIT, not offline filtering.
    with qc.if_test((output,N)):
        qc.x(herald[0])
    qc.measure(herald[0],accepted[0])
    # Crucially, measure the other registers AFTER product projection.
    qc.measure(factors,measurements)
    return qc

def decode(counts,N):
    pb,qb=WIDTHS[N];m=pb+qb-2;w=pb+qb
    total=0;herald_count=0;bad=0;collapsed={}
    prod_hist={}
    for key,n in counts.items():
        # Qiskit register print order is reverse of registration.
        tokens=key.split()
        if len(tokens)!=3:raise ValueError((key,tokens))
        factor_bits,flag_bits,product_bits=tokens
        if len(factor_bits)!=m or len(product_bits)!=w or len(flag_bits)!=1:
            raise ValueError(("register widths",key))
        x=tuple((int(factor_bits,2)>>i)&1 for i in range(m))
        p,q=factor(x,pb,qb)
        measured=int(product_bits,2)
        flag=int(flag_bits,2)
        n=int(n);total+=n
        prod_hist[str(measured)]=prod_hist.get(str(measured),0)+n
        if measured!=p*q or flag!=int(measured==N):
            bad+=n
        if measured==N and flag==1:
            herald_count+=n
            label=f"{p}x{q}"
            collapsed[label]=collapsed.get(label,0)+n
    assert total>0
    pairs=1<<m
    solutions=[factor(tuple((k>>j)&1 for j in range(m)),pb,qb)
        for k in range(pairs) if (lambda x: x[0]*x[1]==N)(
            factor(tuple((k>>j)&1 for j in range(m)),pb,qb))]
    theoretical=len(solutions)/pairs
    return dict(event="midcircuit_arithmetic_projection",N=N,
       shots=total,product_postselected_shots=herald_count,
       postselection_rate=herald_count/total,
       expected_ideal_postselection_rate=theoretical,
       projected_factor_histogram=collapsed,
       expected_factor_pairs=[[int(p),int(q)] for p,q in solutions],
       inside_circuit_conditional_register_verified=(bad==0),
       product_factor_or_herald_inconsistencies=bad,
       zero_hidden_factor_oracle=True,postselection_not_free=True,
       hardware_execution=False,claimed_quantum_speedup=False,
       measured_product_histogram=prod_hist)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--n",type=int,choices=tuple(WIDTHS),required=True)
    p.add_argument("--shots",type=int,default=4096)
    p.add_argument("--no-sim",action="store_true")
    a=p.parse_args()
    if not 128<=a.shots<=32768:raise ValueError("shots must be 128..32768")
    qc=make(a.n)
    print(json.dumps(dict(event="midcircuit_circuit_resources",N=a.n,
         qubits=qc.num_qubits,classical_bits=qc.num_clbits,
         logical_depth=qc.depth(),logical_size=qc.size(),
         ops={str(k):int(v) for k,v in qc.count_ops().items()},
         true_midcircuit_product_measurement=True,
         true_classical_conditioned_herald=True,
         register_measurement_order=["product","herald","factors"])),flush=True)
    if a.no_sim:return
    backend=AerSimulator(method="matrix_product_state",seed_simulator=20261221)
    compiled=transpile(qc,backend,optimization_level=1)
    result=backend.run(compiled,shots=a.shots).result()
    findings=decode(result.get_counts(),a.n)
    assert findings["product_factor_or_herald_inconsistencies"]==0,findings
    assert findings["product_postselected_shots"]>0,findings
    assert set(findings["projected_factor_histogram"])=={
      f"{x[0]}x{x[1]}" for x in findings["expected_factor_pairs"]},findings
    print(json.dumps(findings,sort_keys=True),flush=True)

if __name__=="__main__":main()
