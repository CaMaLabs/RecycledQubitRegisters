#!/usr/bin/env python3
"""Full-product oracle amplification vs uniform quantum and classical factoring.

This is an *ordinary Grover-style* phase oracle around exact reversible ANF
multiplication. It is an engineering baseline, NOT claimed as novel or a
quantum computational advantage. Correct factor pairs are NEVER loaded into
oracle. Oracle tests candidate p*q == public N using all product bits.

Resources include calculate, phase-mark, uncompute, diffuser, measurement.
For small targets, compares raw per-shot factor recovery and circuit counts
with plain sampler and classical odd trial-division baseline. A one-round
amplification advantage in raw quantum shot rate is EXPECTED from Grover,
and is not a speedup without accounting for oracle and QPU time.
"""
import argparse,json,math,collections
from qiskit import QuantumCircuit,QuantumRegister,ClassicalRegister,transpile
from qiskit_aer import AerSimulator
from qrr_optimized_partial_projection_anf import WIDTHS,compute_low_product,factors
from qrr_blind_factor_recovery_cost_benchmark import all_pairs,divisors

def make(N,iterations):
    pb,qb=WIDTHS[N];m=pb+qb-2;w=pb+qb
    cand=QuantumRegister(m,"candidate")
    prod=QuantumRegister(w,"product")
    phase=QuantumRegister(1,"phase")
    outcome=ClassicalRegister(m,"candidate_readout")
    qc=QuantumCircuit(cand,prod,phase,outcome)
    qc.h(cand)
    qc.x(phase);qc.h(phase)
    for _ in range(iterations):
        compute_low_product(qc,cand,prod,pb,qb)
        for j in range(w):
            if ((N>>j)&1)==0:qc.x(prod[j])
        qc.mcx(prod[:],phase[0])
        for j in range(w):
            if ((N>>j)&1)==0:qc.x(prod[j])
        compute_low_product(qc,cand,prod,pb,qb) # uncompute
        qc.h(cand);qc.x(cand);qc.h(cand[-1])
        qc.mcx(cand[:-1],cand[-1])
        qc.h(cand[-1]);qc.x(cand);qc.h(cand)
    qc.measure(cand,outcome)
    return qc

def run(N,shots,rounds):
    pairs,solutions=all_pairs(N)
    baseline_prob=len(solutions)/len(pairs)
    d1,d2,division=divisors(N)
    print(json.dumps(dict(event="classical_reference",N=N,
        trial_division_checks=division,trial_division_result=[d1,d2],
        candidate_pairs=len(pairs),solution_count=len(solutions),
        uniform_hit_probability=baseline_prob)),flush=True)
    sim=AerSimulator(method="matrix_product_state",seed_simulator=1797)
    for repetitions in rounds:
        qc=make(N,repetitions)
        counts=qc.count_ops()
        print(json.dumps(dict(event="grover_resources",N=N,
            iterations=repetitions,qubits=qc.num_qubits,logical_depth=qc.depth(),
            logical_size=qc.size(),operations={str(k):int(v) for k,v in counts.items()})),flush=True)
        compiled=transpile(qc,sim,optimization_level=1)
        result=sim.run(compiled,shots=shots).result()
        hist=collections.Counter()
        for key,count in result.get_counts().items():
            mask=int(key.replace(" ",""),2)
            pb,qb=WIDTHS[N]
            p,q=factors(mask,pb,qb)
            if p>1 and q>1 and p*q==N:
                hist[f"{p}x{q}"]+=count
        hits=sum(hist.values())
        theta=math.asin(math.sqrt(baseline_prob))
        expected=math.sin((2*repetitions+1)*theta)**2
        measured=hits/shots
        sigma=math.sqrt(expected*(1-expected)/shots)
        assert abs(measured-expected)<6*sigma+1/shots,(N,repetitions,measured,expected)
        print(json.dumps(dict(event="grover_factor_recovery",N=N,
            iterations=repetitions,shots=shots,exact_factor_hits=hits,
            measured_raw_probability=measured,
            predicted_grover_probability=expected,
            raw_gain_vs_uniform=measured/baseline_prob,
            exact_pairs=dict(hist),full_product_tested=True,
            oracle_has_no_known_factors=True,
            no_new_algorithm_claimed=True,
            no_end_to_end_advantage_claimed=True)),flush=True)
    print(json.dumps(dict(event="grover_benchmark_complete",N=N,
        rounds=rounds,shots_each=shots)),flush=True)

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--n",type=int,choices=(143,209),required=True)
    ap.add_argument("--shots",type=int,default=1024)
    ap.add_argument("--rounds",type=int,nargs="+",default=[0,1])
    a=ap.parse_args()
    if not 256<=a.shots<=8192 or any(not 0<=r<=3 for r in a.rounds):
        raise ValueError("bounded shots or rounds violated")
    run(a.n,a.shots,a.rounds)
