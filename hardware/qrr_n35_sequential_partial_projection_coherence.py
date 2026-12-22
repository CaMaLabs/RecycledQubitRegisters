#!/usr/bin/env python3
"""Sequential PARTIAL measurement and interference experiment for N=35.

Prepare entangled |p>|q>|(p*q mod 2^k)> by reversible multiplication.
Measure low k product bits, then q=5, while p remains quantum.
A classical conditioned herald inside the SAME circuit marks each event.
For k=2, the target residue 35 mod 4=3 and q=5 leave p in
 (|3>+|7>)/sqrt(2). Computational readout finds p=3 or 7;
 applying H to p's high variable bit yields 0 deterministically.
A dephased control (mid-circuit Z measurement of that bit and then H)
returns random high-bit values. Thus check remaining QUANTUM COHERENCE,
not merely post-hoc classical correlation.
For k=3, q=5 and product low 3 bits=3 project to p=7 exactly.

No QPU submissions, no secret factor oracle, no quantum speedup claim.
"""
import argparse
import json
import math
from qiskit import QuantumCircuit,QuantumRegister,ClassicalRegister,transpile
from qiskit_aer import AerSimulator
from qrr_carry_conditioned_scaling_n143_n209 import ops_for,apply_mult

N=35
OBS_Q=5

def make(k,arm):
    assert k in (1,2,3)
    assert arm in ("z","h","dephased_h")
    factors=QuantumRegister(4,"factors") # p=1+2a+4b; q=1+2c+4d
    residue=QuantumRegister(k,"low_product")
    herald=QuantumRegister(2,"herald")
    low=ClassicalRegister(k,"low")
    q=ClassicalRegister(2,"q")
    low_ok=ClassicalRegister(1,"low_ok")
    q_ok=ClassicalRegister(1,"q_ok")
    if arm=="dephased_h":
        decohered=ClassicalRegister(1,"dephased_bit")
    p=ClassicalRegister(2,"p")
    regs=[factors,residue,herald,low,q,low_ok,q_ok]
    if arm=="dephased_h": regs.append(decohered)
    regs.append(p)
    qc=QuantumCircuit(*regs,name=f"n35_k{k}_{arm}")
    qc.h(factors)
    # Only compute the low k bits, never the full p*q.
    apply_mult(qc,factors,residue,ops_for(3,3,k))
    qc.measure(residue,low)
    with qc.if_test((low,N%(1<<k))):
        qc.x(herald[0])
    qc.measure(herald[0],low_ok)
    # Q measured after product; P remains unmeasured.
    qc.measure(factors[2:],q)
    with qc.if_test((q,(OBS_Q-1)//2)):
        qc.x(herald[1])
    qc.measure(herald[1],q_ok)
    if arm=="dephased_h":
        qc.measure(factors[1],decohered[0])
        # Measurement dephases surviving superposition in factor P.
    if arm in ("h","dephased_h"):
        qc.h(factors[1])
    qc.measure(factors[:2],p)
    return qc

def conditional_p_distribution(counts,k,arm,shots):
    kept=0;out={};conditional_bad=0;hzero=0
    for raw,v in counts.items():
        toks=raw.split()
        if arm=="dephased_h":
            if len(toks)!=6: raise ValueError(("bit layout",raw))
            pstr,dephase,qflag,lflag,qstr,lowstr=toks
        else:
            if len(toks)!=5:raise ValueError(("bit layout",raw))
            pstr,qflag,lflag,qstr,lowstr=toks
        q=1+2*int(qstr,2)
        low=int(lowstr,2)
        weight=int(v)
        cond=(q==OBS_Q and low==N%(1<<k))
        if int(qflag)!=int(q==OBS_Q) or int(lflag)!=int(low==N%(1<<k)):
            conditional_bad+=weight
        if cond:
            kept+=weight
            pencoded=int(pstr,2)
            if arm=="z":
                p=1+2*pencoded
                key=str(p)
            else:
                key=str(pencoded)
                if not ((pencoded>>1)&1):hzero+=weight
            out[key]=out.get(key,0)+weight
    assert kept>0
    assert conditional_bad==0
    return dict(event="partial_quantum_projection",width=k,arm=arm,
        shots=shots,accepted_shots=kept,accepted_fraction=kept/shots,
        measured_q=OBS_Q,target_low_residue=N%(1<<k),
        accepted_outcome_histogram=out,
        h_basis_high_bit_zero_fraction=(hzero/kept if arm!="z" else None),
        coherent_state_claim_tested=(k==2 and arm in ("h","dephased_h")),
        exact_product_not_measured=True,postselection_cost_counted=True,
        hardware_run=False,quantum_speedup_claimed=False)

def ideal_reference(k):
    factor_space=[(p,q) for p in (1,3,5,7) for q in (1,3,5,7)]
    survivors=[p for p,q in factor_space
        if q==OBS_Q and (p*q)%(1<<k)==N%(1<<k)]
    return survivors,len(survivors)/len(factor_space)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--shots",type=int,default=4096)
    a=parser.parse_args()
    if not 256<=a.shots<=32768:raise ValueError("shots 256..32768")
    backend=AerSimulator(method="matrix_product_state",seed_simulator=20261222)
    for k in (1,2,3):
        candidates,rate=ideal_reference(k)
        print(json.dumps(dict(event="public_constraint_reference",width=k,
            surviving_p_given_q5=candidates,expected_joint_postselection_rate=rate)),flush=True)
        arms=("z","h","dephased_h") if k==2 else ("z",)
        circuits=[make(k,arm) for arm in arms]
        for arm,qc in zip(arms,circuits):
            print(json.dumps(dict(event="logical_resources",width=k,arm=arm,
                qubits=qc.num_qubits,depth=qc.depth(),
                operations={str(x):int(n) for x,n in qc.count_ops().items()})),flush=True)
        data=backend.run(transpile(circuits,backend,optimization_level=1),shots=a.shots).result()
        for i,arm in enumerate(arms):
            row=conditional_p_distribution(data.get_counts(i),k,arm,a.shots)
            if arm=="z":
                assert set(row["accepted_outcome_histogram"])==set(map(str,candidates)),row
            if k==2 and arm=="h":
                assert row["h_basis_high_bit_zero_fraction"]>0.97,row
            if k==2 and arm=="dephased_h":
                assert 0.42<row["h_basis_high_bit_zero_fraction"]<0.58,row
            print(json.dumps(row,sort_keys=True),flush=True)

if __name__=="__main__":main()
