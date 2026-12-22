#!/usr/bin/env python3
"""Blind full factor-recovery and classical-cost audit for arithmetic projections.

Public input N, register widths. No correct factors in construction or oracle.
Quantum circuit prepares ALL odd p/q candidates uniformly. Exact reversible
ANF arithmetic computes low bits of p*q, measures successively wider suffix
constraints and finally measures both FULL candidate registers. Evaluates
whether constraints raise *unconditional* probability of finding full factors.

This is a rejection sampler, NOT amplitude amplification. Never confuse
P(correct | accepted) with P(correct per QPU preparation). Compare resource
counts and factor recovery with a direct classical sqrt(N) trial-division
baseline and cheap enumerative modulo-filter control. No quantum advantage
unless end-to-end total resources actually improve.

Simulated using Aer only. Full-product bit widths supported for N143/209.
"""
from __future__ import annotations
import argparse,json,math,collections
from qiskit import QuantumCircuit,QuantumRegister,ClassicalRegister,transpile
from qiskit_aer import AerSimulator
from qrr_optimized_partial_projection_anf import WIDTHS,anf_terms,factors,compute_low_product

def all_pairs(N):
    pb,qb=WIDTHS[N];m=pb+qb-2
    pairs=[factors(i,pb,qb) for i in range(1<<m)]
    correct=[(p,q) for p,q in pairs if p>1 and q>1 and p*q==N]
    assert correct,"Target has no nontrivial representable factors"
    return pairs,correct

def divisors(N):
    tested=0
    for d in range(3,math.isqrt(N)+1,2):
        tested+=1
        if N%d==0:return d,N//d,tested
    return None,None,tested

def resource_circuit(N,k):
    pb,qb=WIDTHS[N];m=pb+qb-2
    candidate=QuantumRegister(m,"factor_bits")
    product=QuantumRegister(k,"product_bits")
    candidate_out=ClassicalRegister(m,"candidate_readout")
    bits_out=ClassicalRegister(k,"product_readout")
    qc=QuantumCircuit(candidate,product,candidate_out,bits_out)
    qc.h(candidate)
    compute_low_product(qc,candidate,product,pb,qb)
    # Mid-circuit product measurement projects the candidate superposition.
    qc.measure(product,bits_out)
    qc.measure(candidate,candidate_out)
    return qc

def evaluate(N,k,counts,shots):
    pb,qb=WIDTHS[N];m=pb+qb-2
    matched=0;factor_hits=0;raw_hist=collections.Counter()
    bad_arithmetic=0
    for key,num in counts.items():
        product_raw,candidate_raw=key.split()
        product=int(product_raw,2)
        mask=int(candidate_raw,2)
        p,q=factors(mask,pb,qb)
        if product!=(p*q)%(1<<k):bad_arithmetic+=num
        if product==N%(1<<k):
            matched+=num
        if p>1 and q>1 and p*q==N:
            factor_hits+=num
            raw_hist[f"{p}x{q}"]+=num
    assert bad_arithmetic==0,(N,k,bad_arithmetic)
    assert factor_hits<=matched,(N,k,matched,factor_hits)
    return dict(event="aer_factor_recovery",N=N,k=k,shots=shots,
                accepted=matched,acceptance=matched/shots,
                exact_factor_hits=factor_hits,
                exact_factor_probability_per_preparation=factor_hits/shots,
                conditional_factor_probability=(factor_hits/matched if matched else None),
                observed_shots_per_exact_factor_hit=(shots/factor_hits if factor_hits else None),
                correct_factor_histogram=dict(raw_hist),
                quantum_speedup_claimed=False)

def expected(N,k):
    pairs,correct=all_pairs(N)
    m=len(pairs)
    valid=[(p,q) for p,q in pairs if (p*q)%(1<<k)==N%(1<<k)]
    return dict(event="exact_reference",N=N,k=k,
                candidates=m,valid_residue_pairs=len(valid),
                actual_factor_pairs=len(correct),
                unconditional_exact_factor_probability=len(correct)/m,
                accepted_fraction=len(valid)/m,
                conditional_exact_factor_probability=len(correct)/len(valid),
                expected_total_preparations_per_exact_hit=m/len(correct),
                expected_rejection_accepted_preparations_per_hit=len(valid)/len(correct),
                ideal_quantum_sampling_advantage_over_uniform_classical=False)

def run(N,shots,widths):
    pb,qb=WIDTHS[N];full=pb+qb
    widths=sorted(set(widths))
    assert all(2<=k<=full for k in widths)
    p,q,division_checks=divisors(N)
    pairs,correct=all_pairs(N)
    print(json.dumps(dict(event="classical_trial_division",N=N,found=[p,q],
                          odd_divisibility_tests=division_checks,
                          candidate_space=len(pairs),
                          correct_factor_pairs=[list(x) for x in correct],
                          public_factor_widths=[pb,qb])),flush=True)
    sim=AerSimulator(method="matrix_product_state",seed_simulator=20261222)
    for k in widths:
        ref=expected(N,k);print(json.dumps(ref,sort_keys=True),flush=True)
        qc=resource_circuit(N,k)
        ops={str(key):int(v) for key,v in qc.count_ops().items()}
        print(json.dumps(dict(event="factor_recovery_logical_resources",N=N,k=k,
             qubits=qc.num_qubits,depth=qc.depth(),operations=ops)),flush=True)
        compiled=transpile(qc,sim,optimization_level=1)
        counts=sim.run(compiled,shots=shots).result().get_counts()
        result=evaluate(N,k,counts,shots)
        print(json.dumps(result,sort_keys=True),flush=True)
        # Compare measured raw shot probability to exact reference, at 6sigma
        prob=ref["unconditional_exact_factor_probability"]
        sigma=math.sqrt(prob*(1-prob)/shots)
        assert abs(result["exact_factor_probability_per_preparation"]-prob)<6*sigma+1/shots,result
        accept=ref["accepted_fraction"]
        sigma=math.sqrt(accept*(1-accept)/shots)
        assert abs(result["acceptance"]-accept)<6*sigma+1/shots,result
    print(json.dumps(dict(event="benchmark_complete",N=N,
        widths=widths,shots_each=shots,
        conclusion="No raw per-preparation factor-finding gain from postselection alone",
        has_full_product_constraint=full in widths)),flush=True)

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--n",type=int,choices=(143,209),required=True)
    ap.add_argument("--shots",type=int,default=2048)
    ap.add_argument("--widths",type=int,nargs="+",default=None)
    args=ap.parse_args()
    if not 256<=args.shots<=16384:raise ValueError("shots out of bounds")
    pb,qb=WIDTHS[args.n]
    widths=args.widths if args.widths else [3,4,5,pb+qb]
    run(args.n,args.shots,widths)
