#!/usr/bin/env python3
"""Conditional arithmetic-state CHSH coherence test for N143/N209.

Prepare uniform odd factors p,q, compute only p*q mod 8 using independently
exhaustive verified low-bit ANF reversible operations. Measure product bits
and the lower factor bits first, retaining p and q's bit-2 qubits.

The conditional state is |Psi+> for N143 (parity 1) or |Phi+> for N209
(parity 0). A local X on q for N143 turns Psi+ into Phi+ before CHSH
measurements. No factor values are used to build the circuits.

Alice bases: A0=Z, A1=X. Bob bases: B0=(Z+X)/sqrt2, B1=(Z-X)/sqrt2.
Each measurement pair is selected before circuit submission; mid-circuit
arithmetic product measurement occurs BEFORE the basis operations.

CHSH = E00+E01+E10-E11. Ideal S=2*sqrt2; classical local bound |S|<=2.
A real-device violation would be an entanglement witness subject to device
and heralding assumptions, NOT device-independent Bell nonlocality,
factoring efficiency or quantum speedup.

The default mode is offline Qiskit Aer only. Real-QPU submission code lives
in qrr_ibm_fez_chsh_runner.py with explicit Open Plan guard and opt-in.
"""
from __future__ import annotations
import argparse,json,math
from collections import Counter
from qiskit import QuantumCircuit,QuantumRegister,ClassicalRegister,transpile
from qiskit_aer import AerSimulator
from qrr_optimized_partial_projection_anf import compute_low_product,WIDTHS,exhaustive_self_test

TARGET_T=2
MEAS_K=3
SETTINGS=((0,0),(0,1),(1,0),(1,1))

def make(N,a,b):
    assert N in WIDTHS and a in (0,1) and b in (0,1)
    pb,qb=WIDTHS[N]
    m=pb+qb-2
    p_target=TARGET_T-1
    q_target=(pb-1)+(TARGET_T-1)
    cand=QuantumRegister(m,"factor_bits")
    prod=QuantumRegister(MEAS_K,"partial_product")
    herald=QuantumRegister(2,"herald")
    meas_prod=ClassicalRegister(MEAS_K,"measured_product")
    lower=ClassicalRegister(2,"measured_lower")
    match_product=ClassicalRegister(1,"product_matches")
    match_lower=ClassicalRegister(1,"lower_matches")
    target=ClassicalRegister(2,"target")
    qc=QuantumCircuit(cand,prod,herald,meas_prod,lower,
                      match_product,match_lower,target,
                      name=f"chsh_N{N}_{a}{b}")
    qc.h(cand)
    compute_low_product(qc,cand,prod,pb,qb)
    qc.measure(prod,meas_prod)
    with qc.if_test((meas_prod,N%8)):
        qc.x(herald[0])
    qc.measure(herald[0],match_product)
    qc.measure([cand[0],cand[pb-1]],lower)
    with qc.if_test((lower,(N%4)>>1)):
        qc.x(herald[1])
    qc.measure(herald[1],match_lower)
    # Map anticorrelated Psi+ to correlated Phi+ by a LOCAL unitary.
    if (N>>TARGET_T)&1: qc.x(cand[q_target])
    alice_angle=0.0 if a==0 else math.pi/2
    bob_angle=math.pi/4 if b==0 else -math.pi/4
    qc.ry(-alice_angle,cand[p_target])
    qc.ry(-bob_angle,cand[q_target])
    qc.measure([cand[p_target],cand[q_target]],target)
    return qc

def decode_rows(rows,N,a,b):
    names=("target","lower_matches","product_matches",
           "measured_lower","measured_product")
    if set(rows)!=set(names):raise AssertionError(("register names",rows.keys()))
    shots=len(rows["target"])
    if not shots or any(len(rows[k])!=shots for k in names):
        raise ValueError("incorrect named readout lengths")
    hist=Counter()
    matched=0;herald_errors=0
    for i in range(shots):
        bits={k:int(rows[k][i],2) for k in names}
        condition=bits["measured_product"]==(N%8) and bits["measured_lower"]==((N%4)>>1)
        if bits["product_matches"]!=int(bits["measured_product"]==N%8) or (
            bits["lower_matches"]!=int(bits["measured_lower"]==((N%4)>>1))):
            herald_errors+=1
        if condition:
            matched+=1
            hist[rows["target"][i]]+=1
    if not matched:raise RuntimeError("zero accepted samples")
    # 2bit readout parity is unaffected by bit order.
    even=sum(v for bitstring,v in hist.items() if bitstring in ("00","11"))
    odd=matched-even
    E=(even-odd)/matched
    return dict(event="chsh_conditional_setting",N=N,setting=f"{a}{b}",
                shots=shots,accepted=matched,acceptance=matched/shots,
                expected_acceptance=1/8,plus=even,minus=odd,E=E,
                stderr=(math.sqrt(max(0,1-E*E)/matched)),
                accepted_histogram=dict(hist),herald_errors=herald_errors,
                device_independent_claim=False,quantum_speedup_claimed=False)

def evaluate(results):
    names={r["setting"]:r for r in results}
    if set(names)!={"00","01","10","11"}:raise ValueError(names)
    sign={"00":1,"01":1,"10":1,"11":-1}
    S=sum(sign[key]*names[key]["E"] for key in sign)
    error=math.sqrt(sum(names[key]["stderr"]**2 for key in sign))
    return dict(event="chsh_aggregate",N=results[0]["N"],S=S,
                classical_bound=2.0,ideal_quantum=2*math.sqrt(2),
                error_estimate=error,
                approximate_z_above_classical=(S-2)/error if error else None,
                settings={k:dict(accepted=v["accepted"],E=v["E"],herald_errors=v["herald_errors"])
                          for k,v in names.items()},
                device_independent_claim=False,quantum_speedup_claimed=False)

def run_aer(N,shots):
    pb,qb=WIDTHS[N]
    print(json.dumps(exhaustive_self_test(pb,qb,3)),flush=True)
    circuits=[make(N,a,b) for a,b in SETTINGS]
    for (a,b),qc in zip(SETTINGS,circuits):
        print(json.dumps(dict(event="chsh_logical_resources",N=N,setting=f"{a}{b}",
          logical_qubits=qc.num_qubits,depth=qc.depth(),operations=dict(qc.count_ops()))),flush=True)
    backend=AerSimulator(method="matrix_product_state",seed_simulator=20261222)
    results=backend.run(transpile(circuits,backend,optimization_level=1),shots=shots).result()
    records=[]
    for idx,(a,b) in enumerate(SETTINGS):
        rows={name:[] for name in
            ("target","lower_matches","product_matches","measured_lower","measured_product")}
        for key,count in results.get_counts(idx).items():
            parts=key.split()
            assert len(parts)==len(rows),(key,parts)
            for name,part in zip(rows,parts):
                rows[name].extend([part]*int(count))
        record=decode_rows(rows,N,a,b)
        assert record["herald_errors"]==0,record
        records.append(record)
        print(json.dumps(record,sort_keys=True),flush=True)
    aggregate=evaluate(records)
    assert aggregate["S"]>2.65,aggregate
    print(json.dumps(aggregate,sort_keys=True),flush=True)

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--n",type=int,choices=(143,209),required=True)
    ap.add_argument("--shots",type=int,default=4096)
    args=ap.parse_args()
    if not 1024<=args.shots<=16384:raise ValueError("shots must be 1024..16384")
    run_aer(args.n,args.shots)
