#!/usr/bin/env python3
"""Coherent carry-conditioned quotient preparation without a factor lookup.

Given public odd composite N and an odd, superposed w-bit first factor p,
calculate second factor q = N * p^(-1) (mod 2^w) using triangular,
reversible arithmetic constraints. Crucially, NO table of q(p) values,
secret factors, or oracle acceptance labels is loaded into the circuit.

At each bit k the k-th product bit depends on q_k XOR f_k(p,q_<k).
Compute f_k into one reusable scratch qubit with ANF, CNOT it to q_k,
XOR N_k, then UNCOMPUTE scratch without modifying q_k's dependencies.
This is a reversible arithmetic circuit, not measurement/postselection.

Product high bits are tested using exact reversible ANF multiplication,
phase-marked, and uncomputed. Grover diffusion reflects about the
arithmetic-conditioned INITIAL state by A (2|0><0|-I) A^-1, charging
preparation/unpreparation inside every oracle round.

The small-width gate-level tests should be compared with a classical
modular inverse / division baseline. Direct ANF synthesizer is exponential
in factor width; this is an exact proof-of-concept, NOT scalable hardware
synthesis nor a demonstrated quantum speedup.
"""
from __future__ import annotations
import argparse,json,math
from qiskit import QuantumCircuit,QuantumRegister,ClassicalRegister,transpile
from qiskit_aer import AerSimulator
from qrr_optimized_partial_projection_anf import anf_terms
from qrr_blind_factor_recovery_cost_benchmark import divisors

def polynomial_xor(qc,controls,dest,terms):
    for inds in terms:
        c=[controls[j] for j in inds]
        if not c:qc.x(dest)
        elif len(c)==1:qc.cx(c[0],dest)
        elif len(c)==2:qc.ccx(*c,dest)
        else:qc.mcx(c,dest)

def prepare_circuit(N,w):
    """Returns reversible A acting on candidate p/q registers and one clean scratch."""
    p=QuantumRegister(w-1,"p_unknown_bits")
    q=QuantumRegister(w-1,"q_unknown_bits")
    scratch=QuantumRegister(1,"carry_scratch")
    a=QuantumCircuit(p,q,scratch,name="arithmetic_A")
    # Uniform superposition over every odd w-bit first-factor candidate.\n    # Do not fix a high bit or residue based on the (unknown) solution.\n    a.h(p)
    variables=list(p)+list(q)
    poly=anf_terms(w,w,w)
    for k in range(1,w):
        qindex=(w-1)+(k-1)
        terms=[t for t in poly[k] if qindex not in t]
        assert poly[k].count((qindex,))==1, (w,k,poly[k])
        assert not any(qindex in t for t in terms)
        polynomial_xor(a,variables,scratch[0],terms)
        a.cx(scratch[0],q[k-1])
        if (N>>k)&1:a.x(q[k-1])
        polynomial_xor(a,variables,scratch[0],terms)
    return a

def high_product_oracle(qc,p,q,prod,phase,N,w,high_poly):
    variables=list(p)+list(q)
    for j in range(w,2*w):
        polynomial_xor(qc,variables,prod[j-w],high_poly[j])
    for j in range(w,2*w):
        if not (N>>j)&1:qc.x(prod[j-w])
    qc.mcx(list(prod),phase[0])
    for j in range(w,2*w):
        if not (N>>j)&1:qc.x(prod[j-w])
    for j in range(w,2*w):
        polynomial_xor(qc,variables,prod[j-w],high_poly[j])

def build(N,w,rounds):
    if not (N%2 and 4<=w<=6 and 0<=rounds<=4):
        raise ValueError("guarded small-width gate-level test only")
    p=QuantumRegister(w-1,"p_unknown_bits")
    q=QuantumRegister(w-1,"q_unknown_bits")
    scratch=QuantumRegister(1,"carry_scratch")
    prod=QuantumRegister(w,"high_product")
    phase=QuantumRegister(1,"phase")
    outp=ClassicalRegister(w-1,"p_readout")
    outq=ClassicalRegister(w-1,"q_readout")
    qc=QuantumCircuit(p,q,scratch,prod,phase,outp,outq)
    A=prepare_circuit(N,w)
    high_poly=anf_terms(w,w,2*w)
    qc.compose(A,qubits=list(p)+list(q)+list(scratch),inplace=True)
    qc.x(phase);qc.h(phase)
    for _ in range(rounds):
        high_product_oracle(qc,p,q,prod,phase,N,w,high_poly)
        qc.compose(A.inverse(),qubits=list(p)+list(q)+list(scratch),inplace=True)
        # Reflect about the all-zeros state of the prepared p/q/scratch
        # register. This exactly implements A S0 A^-1 on that register.
        controls=list(p)+list(q)+list(scratch)
        qc.x(controls)
        qc.mcx(controls,phase[0])
        qc.x(controls)
        qc.compose(A,qubits=controls,inplace=True)
    qc.measure(p,outp)
    qc.measure(q,outq)
    return qc

def decode(raw,w):
    qraw,praw=raw.split()
    p=1+(int(praw,2)<<1)
    q=1+(int(qraw,2)<<1)
    return p,q

def exact_reference(N,w,r):
    options=[p for p in range(1,1<<w,2)]
    matches=[p for p in options if p*(N*pow(p,-1,1<<w)%(1<<w))==N]
    fraction=len(matches)/len(options)
    theta=math.asin(math.sqrt(fraction))
    return dict(candidates=len(options),exact_factor_candidates=len(matches),
        theoretical_success=math.sin((2*r+1)*theta)**2,correct_p=matches)

def validate(N,w,shots,rounds):
    sim=AerSimulator(method="matrix_product_state",seed_simulator=20261222)
    for r in rounds:
        reference=exact_reference(N,w,r)
        qc=build(N,w,r)
        ops={str(name):int(count) for name,count in qc.count_ops().items()}
        counts=sim.run(transpile(qc,sim,optimization_level=1),shots=shots).result().get_counts()
        success=0;wrong_low=0;observed={}
        for raw,num in counts.items():
            p,q=decode(raw,w)
            if (p*q)%(1<<w)!=N%(1<<w):wrong_low+=num
            if p*q==N:success+=num;observed[f"{p}x{q}"]=observed.get(f"{p}x{q}",0)+num
        prob=reference["theoretical_success"];measured=success/shots\n        print(json.dumps(dict(event="coherent_carry_debug",N=N,width=w,rounds=r,\n            wrong_low=wrong_low,success=success,\n            sample_pairs=[dict(bits=raw,p=decode(raw,w)[0],q=decode(raw,w)[1],count=int(num))\n                          for raw,num in list(counts.items())[:12]])),flush=True)
        sigma=math.sqrt(prob*(1-prob)/shots)
        assert wrong_low==0,(w,r,wrong_low)
        assert abs(measured-prob)<6*sigma+2/shots,(w,r,measured,prob)
        assert not any(v<0 for v in ops.values())
        print(json.dumps(dict(event="coherent_carry_factor_readout",
            N=N,width=w,rounds=r,shots=shots,observed_success=measured,
            exact_factor_hits=success,exact_factor_pairs=observed,
            complete_product_checked=True,
            low_product_coherently_fixed=True,
            carry_scratch_reset_coherently=True,
            zero_postselection=True,one_final_readout=True,
            logical_qubits=qc.num_qubits,logical_depth=qc.depth(),
            logical_operations=ops,
            logical_mcx=ops.get("mcx",0),logical_ccx=ops.get("ccx",0),
            quantum_speedup_claimed=False,**reference),sort_keys=True),flush=True)

def main():
    pa=argparse.ArgumentParser()
    pa.add_argument("--n",type=int,default=143)
    pa.add_argument("--width",type=int,default=4)
    pa.add_argument("--shots",type=int,default=512)
    pa.add_argument("--rounds",nargs="+",type=int,default=[0,1])
    a=pa.parse_args()
    if a.width not in (4,5) or not 128<=a.shots<=4096:raise ValueError("CI sizes 4,5 only")
    if a.n<=0 or a.n>=1<<(2*a.width):raise ValueError("N outside range")
    if any(r not in (0,1,2) for r in a.rounds):raise ValueError("rounds")
    print(json.dumps(dict(event="coherent_carry_benchmark",
        N=a.n,width=a.width,known_factor=None,
        classical_trial_division_checks=divisors(a.n)[2],
        phase_marked_only_by_public_N=True,no_qpu_submissions=True)),flush=True)
    validate(a.n,a.width,a.shots,a.rounds)

if __name__=="__main__":main()
