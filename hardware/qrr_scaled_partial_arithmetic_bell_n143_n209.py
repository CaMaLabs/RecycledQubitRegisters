#!/usr/bin/env python3
"""Scaled conditional quantum projection for N=143 and 209.

At arithmetic bit t=1,2,3, prepare superposition over odd factors and compute
ONLY (p*q mod 2^(t+1)) reversibly. Measure that partial product, then measure
all lower factor bits and condition them on a public N-derived boundary:
p_low=N mod 2^t, q_low=1 mod 2^t.
Two factor bits at position t remain unmeasured and form a Bell state
|00>+|11> (N's t bit=0) or |01>+|10> (N's t bit=1).
An inverse Bell transform shows coherent quantum correlations; measuring a
target qubit before the inverse transform yields a dephased 50/50 control.

All circuits use public N and reversible multiplication, never hidden factors.
Post-selection yield and resource costs are reported. Aer simulator only,
no IBM submissions or claims of computational speedup.
"""
import argparse,json
from qiskit import QuantumCircuit,QuantumRegister,ClassicalRegister,transpile
from qiskit_aer import AerSimulator
from qrr_carry_conditioned_scaling_n143_n209 import ops_for,apply_mult

WIDTHS={143:(4,4),209:(4,5)}

def make(N,t,arm):
    assert arm in ("z","bell_inverse","dephased_inverse")
    pb,qb=WIDTHS[N]
    k=t+1
    assert 1<=t<=min(pb,qb)-1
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
    dephased=ClassicalRegister(1,"dephase") if arm=="dephased_inverse" else None
    target=ClassicalRegister(2,"target")
    regs=[cand,prod,herald,meas_prod]
    if lower:regs.append(lower)
    regs.append(match_product)
    if match_lower:regs.append(match_lower)
    if dephased:regs.append(dephased)
    regs.append(target)
    qc=QuantumCircuit(*regs,name=f"N{N}_k{k}_{arm}")
    qc.h(cand)
    apply_mult(qc,cand,prod,ops_for(pb,qb,k))
    qc.measure(prod,meas_prod)
    with qc.if_test((meas_prod,N%(1<<k))):
        qc.x(herald[0])
    qc.measure(herald[0],match_product)
    if lower_size:
        lower_qubits=[cand[i] for i in range(t-1)]+[
            cand[(pb-1)+i] for i in range(t-1)]
        qc.measure(lower_qubits,lower)
        # Bits in p lower register are N's low t bits (excluding fixed odd bit).
        expected_lower=(N%(1<<t))>>1
        with qc.if_test((lower,expected_lower)):
            qc.x(herald[1])
        qc.measure(herald[1],match_lower)
    if dephased:
        qc.measure(cand[p_target],dephased)
    if arm!="z":
        # If the product parity requires anticorrelation, transform Psi+
        # to Phi+ using X on the q target bit, then undo Bell preparation.
        if (N>>t)&1:qc.x(cand[q_target])
        qc.cx(cand[p_target],cand[q_target])
        qc.h(cand[p_target])
    qc.measure([cand[p_target],cand[q_target]],target)
    return qc

def summarize(N,t,arm,counts,shots):
    k=t+1
    lower_size=2*(t-1)
    expected_lower=(N%(1<<t))>>1
    expected_product=N%(1<<k)
    parity=(N>>t)&1
    accepted=0
    outcomes={}
    flag_errors=0
    for raw,num in counts.items():
        parts=raw.split()
        # Qiskit prints classical registers in REVERSE construction order.
        target_bits=parts[0]
        idx=1
        if arm=="dephased_inverse":
            idx+=1
        low_flag=None
        if lower_size:
            low_flag=int(parts[idx],2);idx+=1
        product_flag=int(parts[idx],2);idx+=1
        lower_value=None
        if lower_size:
            lower_value=int(parts[idx],2);idx+=1
        product_value=int(parts[idx],2);idx+=1
        assert idx==len(parts),(raw,parts,idx)
        cond_product=product_value==expected_product
        cond_lower=(lower_value==expected_lower) if lower_size else True
        count=int(num)
        if product_flag!=int(cond_product) or (low_flag is not None and low_flag!=int(cond_lower)):
            flag_errors+=count
        if cond_product and cond_lower:
            accepted+=count
            label=target_bits[::-1]  # p target bit first, q target bit next
            outcomes[label]=outcomes.get(label,0)+count
    assert accepted and flag_errors==0,(N,t,arm,accepted,flag_errors)
    if arm=="z":
        expected={"00","11"} if parity==0 else {"01","10"}
        assert set(outcomes)==expected,(N,t,arm,outcomes,expected)
    elif arm=="bell_inverse":
        assert outcomes=={"00":accepted},(N,t,arm,outcomes)
    else:
        assert set(outcomes)=={"00","10"},(N,t,arm,outcomes)
        ratio=outcomes.get("00",0)/accepted
        assert 0.40<ratio<0.60,(N,t,ratio,outcomes)
    return dict(event="scaled_partial_arithmetic_bell",N=N,arithmetic_bit=t,
       measured_product_width=k,arm=arm,shots=shots,
       accepted_shots=accepted,acceptance=accepted/shots,
       ideal_acceptance=1/(2**(2*(t-1)+1)),
       projected_target_histogram=outcomes,
       anticorrelated=bool(parity),
       herald_errors=flag_errors,
       actual_product_not_fully_measured=True,
       target_qubits_unmeasured_until_witness=(arm!="dephased_inverse"),
       quantum_speedup_claimed=False,ibm_submissions=0)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--n",type=int,choices=(143,209),required=True)
    p.add_argument("--shots",type=int,default=4096)
    args=p.parse_args()
    if not 512<=args.shots<=16384:raise ValueError("shots 512..16384")
    sim=AerSimulator(seed_simulator=20261222,method="matrix_product_state")
    for t in (1,2,3):
        arms=("z","bell_inverse","dephased_inverse")
        circuits=[make(args.n,t,arm) for arm in arms]
        for arm,qc in zip(arms,circuits):
            print(json.dumps(dict(event="resources",N=args.n,t=t,arm=arm,
              qubits=qc.num_qubits,depth=qc.depth(),
              ops={str(k):int(v) for k,v in qc.count_ops().items()})),flush=True)
        result=sim.run(transpile(circuits,sim,optimization_level=1),shots=args.shots).result()
        for i,arm in enumerate(arms):
            print(json.dumps(summarize(args.n,t,arm,
              result.get_counts(i),args.shots),sort_keys=True),flush=True)
if __name__=="__main__":main()
