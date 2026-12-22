#!/usr/bin/env python3
"""Two-stage, zero-postselection arithmetic factor selection vs Grover.

Exact reversible ANF arithmetic. Public N defines low-bit and full-product
phase oracles, with compute/phase/uncompute and standard global diffusion.

Prepare uniform odd candidate factors, amplify low modular-product matches,
then amplify FULL-product matches, measure candidate factor bits ONCE.
No known factor values are used in gate preparation or marking.

A separate exact finite-state vector model evaluates probabilities for all
candidate states, never supplies selected factor indices to circuit.
Costs include partial+full phase oracles, every uncompute and diffuser.
Compare at equal numbers of expensive FULL oracle queries and report
total logical MCX, CCX, depth and expected MCX per correct final readout.
No real hardware access and no new algorithmic advantage claimed.
"""
from __future__ import annotations
import argparse,collections,json,math
from qiskit import QuantumCircuit,QuantumRegister,ClassicalRegister,transpile
from qiskit_aer import AerSimulator
from qrr_optimized_partial_projection_anf import WIDTHS,compute_low_product,factors
from qrr_blind_factor_recovery_cost_benchmark import all_pairs,divisors

def circuit(N,k,low_rounds,full_rounds):
    pb,qb=WIDTHS[N];m=pb+qb-2;w=pb+qb
    cand=QuantumRegister(m,"factor_candidate")
    prod=QuantumRegister(w,"reversible_product")
    phase=QuantumRegister(1,"phase")
    read=ClassicalRegister(m,"final_factor_readout")
    qc=QuantumCircuit(cand,prod,phase,read)
    qc.h(cand);qc.x(phase[0]);qc.h(phase[0])
    def stage(width):
        compute_low_product(qc,cand,prod[:width],pb,qb)
        for j in range(width):
            if not (N>>j)&1:qc.x(prod[j])
        qc.mcx(list(prod[:width]),phase[0])
        for j in range(width):
            if not (N>>j)&1:qc.x(prod[j])
        compute_low_product(qc,cand,prod[:width],pb,qb)
        qc.h(cand);qc.x(cand);qc.h(cand[-1])
        qc.mcx(cand[:-1],cand[-1])
        qc.h(cand[-1]);qc.x(cand);qc.h(cand)
    for _ in range(low_rounds):stage(k)
    for _ in range(full_rounds):stage(w)
    qc.measure(cand,read)
    return qc

def independent_exact(N,k,low_rounds,full_rounds):
    pairs,solutions=all_pairs(N)
    num=len(pairs)
    amplitudes=[1/math.sqrt(num)]*num
    targets=[(p*q==N) for p,q in pairs]
    low=[((p*q)%(1<<k)==N%(1<<k)) for p,q in pairs]
    def reflect(mask):
        for j in range(num):
            if mask[j]:amplitudes[j]=-amplitudes[j]
        mean=sum(amplitudes)/num
        for j in range(num):
            amplitudes[j]=2*mean-amplitudes[j]
    for _ in range(low_rounds):reflect(low)
    for _ in range(full_rounds):reflect(targets)
    return dict(theory_probability=sum(a*a for a,is_target in zip(amplitudes,targets) if is_target),
        marked_low=sum(low),true_pairs=sum(targets),candidates=num,
        theory_norm=sum(a*a for a in amplitudes))

def analyze(N,k,r_low,r_full,shots,sim):
    theory=independent_exact(N,k,r_low,r_full)
    assert abs(theory["theory_norm"]-1)<1e-10
    qc=circuit(N,k,r_low,r_full)
    ops={str(g):int(v) for g,v in qc.count_ops().items()}
    compiled=transpile(qc,sim,optimization_level=1)
    counts=sim.run(compiled,shots=shots).result().get_counts()
    pb,qb=WIDTHS[N];hits=0;hist=collections.Counter()
    for raw,count in counts.items():
        p,q=factors(int(raw.replace(" ",""),2),pb,qb)
        if p>1 and q>1 and p*q==N:
            hits+=count;hist[f"{p}x{q}"]+=count
    observed=hits/shots;p=theory["theory_probability"]
    se=math.sqrt(p*(1-p)/shots)
    assert abs(observed-p)<6*se+2/shots,(N,k,r_low,r_full,p,observed)
    mcx=ops.get("mcx",0);ccx=ops.get("ccx",0)
    row=dict(event="two_stage_factor_trial",N=N,partial_bits=k,
        low_rounds=r_low,full_rounds=r_full,shots=shots,
        theoretical_success=p,observed_success=observed,hits=hits,
        factors=dict(hist),logical_qubits=qc.num_qubits,
        logical_depth=qc.depth(),logical_mcx=mcx,logical_ccx=ccx,
        logical_gates=ops,logical_mcx_per_expected_hit=(mcx/p if p else None),
        zero_postselection=True,one_final_measurement=True,
        true_factors_not_embedded_in_circuit=True,
        oracle_marking_uses_public_N_only=True,
        real_qpu_jobs=0,quantum_speedup_claimed=False,**theory)
    print(json.dumps(row,sort_keys=True),flush=True)
    return row

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--n",type=int,choices=(143,209),required=True)
    ap.add_argument("--shots",type=int,default=2048)
    a=ap.parse_args()
    if not 512<=a.shots<=8192:raise ValueError("shots")
    sim=AerSimulator(method="matrix_product_state",seed_simulator=20261222)
    pb,qb=WIDTHS[a.n];full=pb+qb
    factors_true=all_pairs(a.n)[1]
    print(json.dumps(dict(event="benchmark_setup",N=a.n,
        candidate_space=1<<(pb+qb-2),real_factors_count=len(factors_true),
        public_N_only=True,shots_per_circuit=a.shots,
        classical_divisions=divisors(a.n)[2])),flush=True)
    # 0/1 full query with low constraint; 2-full-query reference to measure
    # whether gains survive equal full oracle count.
    schedules=[(4,0,1),(5,0,1),(4,1,1),(5,1,1),
               (5,2,1),(full,0,2),(4,1,2),(5,1,2)]
    rows=[analyze(a.n,k,r1,r2,a.shots,sim) for k,r1,r2 in schedules]
    basic=next(r for r in rows if r["low_rounds"]==0 and r["full_rounds"]==1)
    viable=[r for r in rows if r["low_rounds"] and r["full_rounds"]==1]
    best=max(viable,key=lambda r:r["theoretical_success"])
    cheapest=min(viable,key=lambda r:r["logical_mcx_per_expected_hit"])
    assert best["theoretical_success"]>basic["theoretical_success"]
    assert cheapest["logical_mcx_per_expected_hit"]<basic["logical_mcx_per_expected_hit"]
    print(json.dumps(dict(event="two_stage_result_summary",N=a.n,
        full_oracle_baseline=dict(p=basic["theoretical_success"],
            mcx=basic["logical_mcx"],mcx_per_hit=basic["logical_mcx_per_expected_hit"]),
        best_one_full_query=dict(k=best["partial_bits"],low_rounds=best["low_rounds"],
            p=best["theoretical_success"],mcx=best["logical_mcx"]),
        best_mcx_per_hit=dict(k=cheapest["partial_bits"],
            low_rounds=cheapest["low_rounds"],p=cheapest["theoretical_success"],
            mcx_per_hit=cheapest["logical_mcx_per_expected_hit"]),
        caveat="Fixed small-size heuristic, not asymptotic factoring advantage",
        all_results_validated_with_independent_exact_amplitude_model=True,
        real_hardware_runs=0),sort_keys=True),flush=True)

if __name__=="__main__":main()
