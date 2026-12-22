#!/usr/bin/env python3
"""Algebraically minimized reversible low-product encoding for odd factors.

Möbius-transform truth tables into algebraic normal form (ANF) over GF(2).
For each output bit j of p*q mod 2^k, directly XOR the AND-monomials into
the output product qubit. Unlike generic schoolbook ripple arithmetic this
does not compute carries which subsequently cancel.

Critical identity for all odd p=1+2a+4b+..., q=1+2c+4d+...:
  product bit 0 = 1
  product bit 1 = a XOR c
  product bit 2 = b XOR d
  product bit 3 = p_bit3 XOR q_bit3 XOR a*c XOR a*d XOR b*c XOR b*d
(where a,b are factor p bits 1,2, c,d factor q bits 1,2).
All generated terms depend only on public bit widths, NOT on target factor
solutions. Conditional projection and Bell witness are otherwise identical
to qrr_scaled_partial_arithmetic_bell_n143_n209.make.

The module includes exhaustive reversible bitwise validation.
"""
import argparse
import json
from qiskit import QuantumCircuit,QuantumRegister,ClassicalRegister,transpile
from qiskit_aer import AerSimulator
from qrr_scaled_partial_arithmetic_bell_n143_n209 import WIDTHS,summarize

def factors(mask,pb,qb):
    a=pb-1
    p=1+sum(((mask>>i)&1)<<(i+1) for i in range(a))
    q=1+sum(((mask>>(a+j))&1)<<(j+1) for j in range(qb-1))
    return p,q

def anf_terms(pb,qb,k):
    m=pb+qb-2
    terms=[]
    for output_bit in range(k):
        f=[((lambda p,q:p*q)(*factors(mask,pb,qb))>>output_bit)&1
            for mask in range(1<<m)]
        # Fast Möbius transform gives XOR/AND polynomial coefficients.
        for bit in range(m):
            for mask in range(1<<m):
                if mask&(1<<bit): f[mask]^=f[mask^(1<<bit)]
        terms.append([
            tuple(i for i in range(m) if mask&(1<<i))
            for mask,coefficient in enumerate(f) if coefficient
        ])
    return terms

def compute_low_product(qc,unknown,product,pb,qb):
    poly=anf_terms(pb,qb,len(product))
    for target,monomials in enumerate(poly):
        for control_indices in monomials:
            controls=[unknown[i] for i in control_indices]
            if not controls: qc.x(product[target])
            elif len(controls)==1:qc.cx(controls[0],product[target])
            elif len(controls)==2:qc.ccx(*controls,product[target])
            else:qc.mcx(controls,product[target])

def exhaustive_self_test(pb,qb,k):
    terms=anf_terms(pb,qb,k)
    m=pb+qb-2
    for mask in range(1<<m):
        p,q=factors(mask,pb,qb)
        v=0
        for j,monomials in enumerate(terms):
            if sum(all(mask & (1<<bit) for bit in term) for term in monomials)%2:
                v|=1<<j
        if v!=(p*q)%(1<<k):
            raise AssertionError((pb,qb,k,mask,p,q,v))
    return dict(event="optimized_anf_exhaustive_arithmetic_validation",
                p_width=pb,q_width=qb,k=k,cases=1<<m,passed=True,
                anf_terms_per_product_bit=[len(x) for x in terms],
                nonlinear_terms=sum(len(m) >= 2 for x in terms for m in x))

def make(N,t,arm):
    assert N in WIDTHS and t in (1,2,3)
    assert arm in ("z","bell_inverse","dephased_inverse")
    pb,qb=WIDTHS[N]
    k=t+1
    m=pb+qb-2
    p_target=t-1
    q_target=(pb-1)+(t-1)
    cand=QuantumRegister(m,"factor_bits")
    prod=QuantumRegister(k,"partial_product")
    herald=QuantumRegister(2,"herald")
    meas_prod=ClassicalRegister(k,"measured_product")
    lower_size=2*(t-1)
    lower=ClassicalRegister(lower_size,"measured_lower") if lower_size else None
    match_product=ClassicalRegister(1,"product_matches")
    match_lower=ClassicalRegister(1,"lower_matches") if lower_size else None
    deco=ClassicalRegister(1,"dephase") if arm=="dephased_inverse" else None
    target=ClassicalRegister(2,"target")
    regs=[cand,prod,herald,meas_prod]
    if lower: regs.append(lower)
    regs.append(match_product)
    if match_lower: regs.append(match_lower)
    if deco: regs.append(deco)
    regs.append(target)
    qc=QuantumCircuit(*regs,name=f"N{N}_t{t}_ANF_{arm}")
    qc.h(cand)
    compute_low_product(qc,cand,prod,pb,qb)
    qc.measure(prod,meas_prod)
    with qc.if_test((meas_prod,N%(1<<k))):
        qc.x(herald[0])
    qc.measure(herald[0],match_product)
    if lower_size:
        lower_qubits=[cand[i] for i in range(t-1)]+[
            cand[(pb-1)+i] for i in range(t-1)]
        qc.measure(lower_qubits,lower)
        expected_lower=(N%(1<<t))>>1
        with qc.if_test((lower,expected_lower)):
            qc.x(herald[1])
        qc.measure(herald[1],match_lower)
    if deco:qc.measure(cand[p_target],deco)
    if arm!="z":
        if (N>>t)&1: qc.x(cand[q_target])
        qc.cx(cand[p_target],cand[q_target])
        qc.h(cand[p_target])
    qc.measure([cand[p_target],cand[q_target]],target)
    return qc

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--n",type=int,choices=(143,209),required=True)
    ap.add_argument("--shots",type=int,default=1024)
    a=ap.parse_args()
    sim=AerSimulator(method="matrix_product_state",seed_simulator=20261222)
    pb,qb=WIDTHS[a.n]
    for t in (1,2,3):
        print(json.dumps(exhaustive_self_test(pb,qb,t+1)),flush=True)
        arms=("z","bell_inverse","dephased_inverse")
        circuits=[make(a.n,t,arm) for arm in arms]
        for arm,qc in zip(arms,circuits):
            print(json.dumps(dict(event="anf_resources",N=a.n,t=t,arm=arm,
                qubits=qc.num_qubits,depth=qc.depth(),ops=dict(qc.count_ops()))),flush=True)
        result=sim.run(transpile(circuits,sim,optimization_level=1),shots=a.shots).result()
        # Use same independently checked decoder as generic multiplication test.
        for i,arm in enumerate(arms):
            original=summarize(a.n,t,arm,result.get_counts(i),a.shots)
            assert original["herald_errors"]==0
            if arm=="bell_inverse":
                assert original["projected_target_histogram"]=={"00":original["accepted_shots"]}
            print(json.dumps(dict(original,event="optimized_anf_projection")),flush=True)

if __name__=="__main__":main()
