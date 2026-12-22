#!/usr/bin/env python3
"""Entanglement witness after measuring a partial arithmetic constraint.

N=35, odd three-bit p,q. Prepare |p,q,p*q mod 8> coherently.
Measure product residue 3, then measure only LOW variable bit of q: c=0
(q in {1,5}), leaving p and the upper q bit unmeasured.

Conditional subspace: |p=3,q=1> + |p=7,q=5> (equal amplitudes).
The high variable bits (p_hi,q_hi) form a Bell |00>+|11> state.
This is a *nontrivial* entanglement witness, unlike checking coherence of a
free unused bit. Measure in Z, or apply CNOT(p_hi,q_hi), H(p_hi), and measure:
coherent Bell gives (0,0); dephasing p_hi BEFORE inverse Bell transform
gives p_hi approximately half 0 and half 1, with q_hi 0.

No hidden factor values are used in circuit generation, only public residue
35 mod 8 and measured q-low bit. Full factor values are not measured until
the end. No QPU submission or quantum speedup claim.
"""
import argparse,json
from qiskit import QuantumCircuit,QuantumRegister,ClassicalRegister,transpile
from qiskit_aer import AerSimulator
from qrr_carry_conditioned_scaling_n143_n209 import ops_for,apply_mult

def make(arm):
    assert arm in ("z","bell_inverse","dephased_inverse")
    unknown=QuantumRegister(4,"factors")  # p low/high x[0/1], q low/high x[2/3]
    product=QuantumRegister(3,"low_product")
    herald=QuantumRegister(2,"herald")
    low=ClassicalRegister(3,"low_result")
    qlo=ClassicalRegister(1,"q_low_bit")
    prod_flag=ClassicalRegister(1,"low_matches_35")
    qlo_flag=ClassicalRegister(1,"q_low_is_zero")
    if arm=="dephased_inverse":
        deco=ClassicalRegister(1,"dephased_p_high")
    pout=ClassicalRegister(2,"p_readout")
    qhigh=ClassicalRegister(1,"q_high_readout")
    regs=[unknown,product,herald,low,qlo,prod_flag,qlo_flag]
    if arm=="dephased_inverse":regs.append(deco)
    regs.extend((pout,qhigh))
    qc=QuantumCircuit(*regs,name="n35_partial_bell_"+arm)
    qc.h(unknown)
    apply_mult(qc,unknown,product,ops_for(3,3,3))
    qc.measure(product,low)
    with qc.if_test((low,35%8)):
        qc.x(herald[0])
    qc.measure(herald[0],prod_flag)
    qc.measure(unknown[2],qlo)
    with qc.if_test((qlo,0)):
        qc.x(herald[1])
    qc.measure(herald[1],qlo_flag)
    if arm=="dephased_inverse":
        qc.measure(unknown[1],deco)
    if arm!="z":
        qc.cx(unknown[1],unknown[3])
        qc.h(unknown[1])
    qc.measure(unknown[:2],pout)
    qc.measure(unknown[3],qhigh)
    return qc

def analyze(raw,arm,shots):
    accepted=0
    outcomes={}
    bad_flags=0
    for key,count in raw.items():
        tokens=key.split()
        if arm=="dephased_inverse":
            if len(tokens)!=7:raise ValueError((arm,key,tokens))
            q_hi,p_bits,dec,ql_flag,pr_flag,ql,low=tokens
        else:
            if len(tokens)!=6:raise ValueError((arm,key,tokens))
            q_hi,p_bits,ql_flag,pr_flag,ql,low=tokens
        low_value=int(low,2);qlo=int(ql,2)
        n=int(count)
        if int(pr_flag)!=int(low_value==3) or int(ql_flag)!=int(qlo==0):
            bad_flags+=n
        if low_value==3 and qlo==0:
            accepted+=n
            pcode=int(p_bits,2)
            # a (p low), b (p high), d (q high).
            a=pcode&1;b=(pcode>>1)&1;d=int(q_hi,2)
            label=f"{b}{d}"
            outcomes[label]=outcomes.get(label,0)+n
            if a!=1:raise AssertionError(("impossible p low in accepted branch",arm,key))
    if accepted==0:raise AssertionError("no accepted samples")
    if bad_flags:raise AssertionError(("classical herald failure",bad_flags))
    if arm=="z":
        assert set(outcomes)=={"00","11"},outcomes
    elif arm=="bell_inverse":
        assert outcomes=={"00":accepted},outcomes
    else:
        assert set(outcomes)=={"00","10"},outcomes
        frac=outcomes.get("00",0)/accepted
        assert 0.42<frac<0.58,(arm,outcomes,frac)
    return dict(event="partial_product_entanglement_witness",
       arm=arm,shots=shots,accepted_shots=accepted,
       acceptance_rate=accepted/shots,
       expected_acceptance_rate=0.125,
       conditional_high_bit_histogram=outcomes,
       public_low_product_residue=3,measured_q_low_bit=0,
       expected_z_pairs=["3x1","7x5"],
       full_q_not_measured_before_witness=True,
       p_not_measured_before_witness=(arm!="dephased_inverse"),
       conditioned_herald_errors=bad_flags,
       quantum_coherence_evidence=(arm=="bell_inverse"),
       no_quantum_speedup_claim=True,no_ibm_job=True)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--shots",type=int,default=4096)
    args=ap.parse_args()
    if not 256<=args.shots<=32768:raise ValueError("shots 256..32768")
    backend=AerSimulator(seed_simulator=20261223,method="matrix_product_state")
    arms=("z","bell_inverse","dephased_inverse")
    circuits=[make(arm) for arm in arms]
    for arm,qc in zip(arms,circuits):
        print(json.dumps(dict(event="logical_resource",arm=arm,qubits=qc.num_qubits,
              depth=qc.depth(),operations={str(k):int(v) for k,v in qc.count_ops().items()})),flush=True)
    results=backend.run(transpile(circuits,backend,optimization_level=1),
                        shots=args.shots).result()
    for i,arm in enumerate(arms):
        print(json.dumps(analyze(results.get_counts(i),arm,args.shots),sort_keys=True),flush=True)
if __name__=="__main__":main()
