#!/usr/bin/env python3
"""N=35 constraint-conditioned quantum factoring, exact public multiplication oracle.

This uses *actual reversible multiplication* of two unknown odd 3-bit factors:
p=1+2a+4b, q=1+2c+4d. A 6-bit product register is built by
controlled binary increments including cross-products, not by a hidden
factorization lookup table. Candidate superposition, coherent phase marking,
uncomputation, amplification and post-selection are all modeled as gates.

Three arms: uniform sampling, low-bit (carry-boundary) Grover amplification
(p*q mod 8 == 35 mod 8), and full-product amplification (p*q == 35).
All samples are verified against exact public multiplication. True factors
are never used to build the oracles. Ideal simulator by default, NO QPU jobs.
"""
from __future__ import annotations
import argparse, json, math
from qiskit import QuantumCircuit, QuantumRegister, ClassicalRegister, transpile
from qiskit_aer import AerSimulator

N=35
# Index convention: cand=[a,b,c,d] where p=1+2a+4b,q=1+2c+4d.
# p*q=1+2a+4b+2c+4d+4ac+8ad+8bc+16bd.
TERMS=((2,(0,)),(4,(1,)),(2,(2,)),(4,(3,)),
       (4,(0,2)),(8,(0,3)),(8,(1,2)),(16,(1,3)))
MODULUS=64

def candidate_from_bits(x):
    return (1+2*x[0]+4*x[1],1+2*x[2]+4*x[3])

def gate_sequence():
    seq=[((),4)] # initialize constant 1 into the product register
    for value,ctrl in TERMS:
        k=int(math.log2(value))
        # Carry ripple: process high bits first so the old low bits are intact.
        for j in range(5,k,-1):
            seq.append((tuple(ctrl)+tuple(range(4+k,4+j)),4+j))
        seq.append((tuple(ctrl),4+k))
    return seq

OPS=gate_sequence()

def apply_product(qc,cand,work,inverse=False,width=6):
    # Carry-boundary oracle only needs the low-width product; do not compute
    # or uncompute higher bits when checking a low-bit boundary.
    q=list(cand)+list(work)
    seq=[op for op in OPS if op[1]<4+width]
    for controls,target in (reversed(seq) if inverse else seq):
        if not controls:qc.x(q[target])
        elif len(controls)==1:qc.cx(q[controls[0]],q[target])
        else:qc.mcx([q[i] for i in controls],q[target])

def compare(qc,work,phase,width):
    target=N% (1<<width)
    for j in range(width):
        if not (target>>j)&1:qc.x(work[j])
    qc.mcx(list(work[:width]),phase)
    for j in range(width):
        if not (target>>j)&1:qc.x(work[j])

def diffuser(qc,cand):
    qc.h(cand);qc.x(cand);qc.h(cand[3])
    qc.mcx(list(cand[:3]),cand[3])
    qc.h(cand[3]);qc.x(cand);qc.h(cand)

def build(arm):
    cand=QuantumRegister(4,"candidate")
    work=QuantumRegister(6,"product")
    phase=QuantumRegister(1,"phase")
    measured=ClassicalRegister(10,"readout")
    qc=QuantumCircuit(cand,work,phase,measured,name="factor35_"+arm)
    qc.h(cand)
    iterations=0 if arm=="plain" else (1 if arm=="low" else 2)
    if iterations:
        qc.x(phase[0]);qc.h(phase[0])
        width=3 if arm=="low" else 6
        for _ in range(iterations):
            apply_product(qc,cand,work,width=width)
            compare(qc,work,phase[0],width)
            apply_product(qc,cand,work,True,width=width)
            diffuser(qc,cand)
    apply_product(qc,cand,work)
    qc.measure(cand,measured[:4])
    qc.measure(work,measured[4:])
    return qc

def decode(counts,arm):
    samples=0;correct=0;low=0;mismatch=0
    hist={}
    for bits,count in counts.items():
        bits=bits.replace(" ","")
        assert len(bits)==10,(bits,arm)
        x=tuple(int(bits[9-i]) for i in range(4))
        observed=sum(int(bits[9-i])<< (i-4) for i in range(4,10))
        p,q=candidate_from_bits(x)
        weight=int(count);samples+=weight
        if observed!=p*q:mismatch+=weight
        if observed==p*q and (p*q)%8==N%8:low+=weight
        if observed==p*q and p*q==N:correct+=weight
        key=f"{p}x{q}"
        hist[key]=hist.get(key,0)+weight
    theoretical=({"plain":2/16,"low":2/4,"full":math.sin(5*math.asin(math.sqrt(2/16)))**2}[arm])
    return dict(event="factor35_quantum_postselection",target_N=N,
        arm=arm,shots=samples,exact_factor_shots=correct,
        exact_factor_rate=correct/samples,low_boundary_shots=low,
        low_boundary_rate=low/samples,
        arithmetic_mismatch_shots=mismatch,measured_histogram=hist,
        theoretical_exact_rate=theoretical,
        full_product_verified=True,hardware_submitted=False,
        claimed_quantum_advantage=False)

def selftest():
    # Classical unit test of the *public arithmetic* gate specification.
    for k in range(16):
        x=tuple((k>>j)&1 for j in range(4))
        p,q=candidate_from_bits(x)
        acc=0
        for controls,target in OPS:
            if not controls or all(((k>>a)&1 if a<4 else (acc>>(a-4))&1) for a in controls):
                acc ^= 1<<(target-4)
        assert acc==p*q,(x,acc,p*q)
        for controls,target in reversed(OPS):
            if not controls or all(((k>>a)&1 if a<4 else (acc>>(a-4))&1) for a in controls):
                acc ^= 1<<(target-4)
        assert acc==0,(x,acc)
    assert sorted((p,q) for k in range(16)
                  for p,q in [candidate_from_bits(tuple((k>>j)&1 for j in range(4)))]
                  if p*q==N)==[(5,7),(7,5)]
    print(json.dumps(dict(event="arithmetic_truth_table",
        basis_cases=16,forward_and_inverse_verified=True,
        target=N,oracle_depends_on_hidden_factors=False)),flush=True)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--shots",type=int,default=2048)
    p.add_argument("--selftest-only",action="store_true")
    a=p.parse_args()
    selftest()
    if a.selftest_only:return
    if not 128<=a.shots<=8192:raise ValueError("128..8192 shots")
    backend=AerSimulator(seed_simulator=3517)
    circuits=[build(arm) for arm in ("plain","low","full")]
    for arm,qc in zip(("plain","low","full"),circuits):
        print(json.dumps(dict(event="logical_resource",
           arm=arm,num_qubits=qc.num_qubits,logical_depth=qc.depth(),
           ops=dict(qc.count_ops()))),flush=True)
    compiled=transpile(circuits,backend,optimization_level=1)
    res=backend.run(compiled,shots=a.shots).result()
    for i,arm in enumerate(("plain","low","full")):
        print(json.dumps(decode(res.get_counts(i),arm),sort_keys=True),flush=True)

if __name__=="__main__":main()
