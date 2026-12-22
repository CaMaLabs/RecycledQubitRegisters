#!/usr/bin/env python3
"""One-readout factor recovery: coherent low-bit constraints vs full Grover oracle.

No secret factors in circuits. Public N alone defines arithmetic phase marks.
A final factor-register measurement is made exactly once per preparation.
Zero postselection. Verify EVERY reported factor pair against exact product.
Honest accounting: partial-product phase marks amplify *all* modular matches,
not merely the real factors. Full mark uses complete reversible product.

Reported ideal theory is derived by independently counting candidate pairs
for the AUDIT ONLY, never loading factor positions into a quantum circuit.
A single Grover round is the closest fixed-query version of 'first round'.
"""
import argparse,collections,json,math
from qiskit import QuantumCircuit,QuantumRegister,ClassicalRegister,transpile
from qiskit_aer import AerSimulator
from qrr_optimized_partial_projection_anf import WIDTHS,compute_low_product,factors
from qrr_blind_factor_recovery_cost_benchmark import all_pairs,divisors

def make(N,k,rounds):
    pb,qb=WIDTHS[N];m=pb+qb-2
    candidates=QuantumRegister(m,"candidate")
    product=QuantumRegister(k,"product")
    phase=QuantumRegister(1,"phase")
    readout=ClassicalRegister(m,"factor_pair")
    qc=QuantumCircuit(candidates,product,phase,readout)
    qc.h(candidates)
    qc.x(phase[0]);qc.h(phase[0])
    # Exact ANF reversible multiplication, compare to public N, uncompute.
    for _ in range(rounds):
        compute_low_product(qc,candidates,product,pb,qb)
        for j in range(k):
            if not (N>>j)&1:qc.x(product[j])
        qc.mcx(product[:],phase[0])
        for j in range(k):
            if not (N>>j)&1:qc.x(product[j])
        compute_low_product(qc,candidates,product,pb,qb)
        qc.h(candidates);qc.x(candidates);qc.h(candidates[-1])
        qc.mcx(candidates[:-1],candidates[-1])
        qc.h(candidates[-1]);qc.x(candidates);qc.h(candidates)
    qc.measure(candidates,readout)
    return qc

def exact_theory(N,k,rounds):
    pairs,solutions=all_pairs(N)
    valid=[pair for pair in pairs if (pair[0]*pair[1])%(1<<k)==N%(1<<k)]
    marked=len(valid);total=len(pairs);sol=len(solutions)
    theta=math.asin(math.sqrt(marked/total))
    p_marked=math.sin((2*rounds+1)*theta)**2
    p_factor=p_marked*sol/marked
    return dict(search_space=total,modular_matches=marked,true_factor_pairs=sol,
        theoretical_marked_probability=p_marked,
        theoretical_exact_factor_probability=p_factor,
        theoretical_success_of_one_measurement=p_factor,
        invalid_marked_pairs=marked-sol)

def benchmark(N,shots,widths,rounds):
    pb,qb=WIDTHS[N];full=pb+qb
    d1,d2,tests=divisors(N)
    print(json.dumps(dict(event="classical_division_reference",N=N,
       factors=[d1,d2],odd_divisibility_checks=tests)),flush=True)
    backend=AerSimulator(method="matrix_product_state",seed_simulator=20261222)
    for k in widths:
        for rep in rounds:
            expected=exact_theory(N,k,rep)
            qc=make(N,k,rep)
            compiled=transpile(qc,backend,optimization_level=1)
            data=backend.run(compiled,shots=shots).result().get_counts()
            successes=0;hist=collections.Counter()
            for bits,count in data.items():
                mask=int(bits.replace(" ",""),2)
                p,q=factors(mask,pb,qb)
                if p>1 and q>1 and p*q==N:
                    successes+=count;hist[f"{p}x{q}"]+=count
            observed=successes/shots
            p=expected["theoretical_exact_factor_probability"]
            stderr=math.sqrt(p*(1-p)/shots)
            assert abs(observed-p)<=6*stderr+2/shots,(N,k,rep,p,observed)
            ops={str(g):int(n) for g,n in qc.count_ops().items()}
            print(json.dumps(dict(event="one_measurement_factor_audit",
                N=N,product_bits=k,is_full_oracle=(k==full),rounds=rep,
                shots=shots,successful_first_measurements=successes,
                observed_first_measurement_success=observed,
                observed_factor_pairs=dict(hist),
                logical_qubits=qc.num_qubits,logical_depth=qc.depth(),
                logical_mcx=ops.get("mcx",0),logical_ccx=ops.get("ccx",0),
                all_gates=ops,zero_postselection=True,
                invalid_candidates_not_explicitly_measured=True,
                oracle_uses_only_public_N=True,
                quantum_speedup_claimed=False,**expected),sort_keys=True),flush=True)
    print(json.dumps(dict(event="one_measurement_benchmark_complete",
        N=N,shots=shots,widths=widths,rounds=rounds)),flush=True)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--n",type=int,choices=(143,209),required=True)
    parser.add_argument("--shots",type=int,default=1024)
    parser.add_argument("--widths",type=int,nargs="+",default=None)
    parser.add_argument("--rounds",type=int,nargs="+",default=[0,1])
    a=parser.parse_args()
    if not 256<=a.shots<=4096 or any(r not in (0,1,2) for r in a.rounds):
        raise ValueError("bounded shots or 0..2 coherent rounds only")
    pb,qb=WIDTHS[a.n]
    widths=a.widths if a.widths else [3,4,5,pb+qb]
    if any(k<2 or k>pb+qb for k in widths):raise ValueError("product bits invalid")
    benchmark(a.n,a.shots,widths,a.rounds)
