#!/usr/bin/env python3
"""Large-width known-divisor QRR arithmetic identity and honest attempt audit.

No quantum-hardware or Qiskit allocation. For odd, classical known p, solve
p*q = N (mod 2**k) via Newton/Hensel inverse. This is exact for q if q<2**k
and p divides N; otherwise modular congruence ALONE does not prove divisibility.

Compare against Python divmod (classical reference) and count expected trials
if q were instead prepared as a uniform odd quantum superposition with a
full-product postselection. Count preparation probability, including failure.

Runs deterministic test products of 64..4096 bits with known odd (not assumed
prime) factor p. Honest boundary: this tests algebraic scalability ONLY, not
a reversible quantum circuit nor quantum hardware nor computational advantage.
"""
from __future__ import annotations
import argparse,hashlib,json,math,time

LOG10_TWO=math.log10(2)

def deterministic_odd(width:int,tag:str)->int:
    if width<3:raise ValueError("width")
    size=(width+7)//8
    digest=hashlib.shake_256(f"QRR deterministic known-factor scaling {tag} {width}".encode()).digest(size)
    v=int.from_bytes(digest,"big") & ((1<<width)-1)
    return v | (1<<(width-1)) | 1

def inverse_mod_power2(odd:int,bits:int):
    """Newton doubling: if odd*x=1 mod 2^t then x(2-odd*x)=1 mod 2^(2t)."""
    if odd%2==0 or bits<1:raise ValueError("odd divisor and positive bits required")
    inverse=1;covered=1;steps=0
    while covered<bits:
        covered=min(2*covered,bits)
        modulus=(1<<covered)-1
        inverse=(inverse*(2-odd*inverse))&modulus
        assert (odd*inverse)&modulus==1
        steps+=1
    return inverse,steps

def recover(N:int,p:int,q_width:int):
    if not (N>0 and p>0 and p%2 and q_width>=1):raise ValueError
    mod=1<<q_width
    inverse,steps=inverse_mod_power2(p,q_width)
    q_mod=(N*inverse)&(mod-1)
    # Necessary-and-sufficient exact check, including size. This is NOT free.
    validated=(q_mod>1 and p*q_mod==N)
    quotient,remainder=divmod(N,p)
    assert validated==(remainder==0 and quotient==q_mod and quotient>1)
    return q_mod,validated,quotient,remainder,steps

def sample(bits:int,p_bits:int):
    assert p_bits>=3 and bits-p_bits>=3
    q_bits=bits-p_bits
    p=deterministic_odd(p_bits,f"p_{bits}")
    q=deterministic_odd(q_bits,f"q_{bits}")
    N=p*q
    assert N.bit_length() in (bits-1,bits)
    start=time.perf_counter_ns()
    recovered,accepted,quotient,remainder,steps=recover(N,p,q_bits)
    elapsed=time.perf_counter_ns()-start
    assert accepted and recovered==q and quotient==q and remainder==0
    # Adversarial near product: modular division still yields a residue;
    # a full multiplication equality check must reject it.
    falseN=N+2
    false_q,valid_false,_,false_remainder,_=recover(falseN,p,q_bits)
    assert not valid_false and false_remainder!=0 and false_q!=q
    # If the other factor had been a uniform superposition of odd q values,
    # exactly one of 2^(q_bits-2) odd q with its top bit set matches. Here
    # model ALL odd bit-width-q values (1..2^qbits-1), 2^(qbits-1) states.
    log10_rejection_attempts=(q_bits-1)*LOG10_TWO
    row=dict(event="large_known_factor_scaling",
        requested_product_bits=bits,actual_product_bits=N.bit_length(),
        known_factor_bits=p_bits,unknown_factor_bits=q_bits,
        product_hash_sha256=hashlib.sha256(N.to_bytes((N.bit_length()+7)//8,"big")).hexdigest()[:16],
        known_factor_is_odd=True,unknown_factor_recovered_exactly=True,
        no_unknown_factor_in_algorithm=True,
        full_multiplication_verified=True,
        nondivisible_nearby_input_rejected=True,
        newton_inverse_doubling_steps=steps,
        classical_divmod_operations=1,
        approximate_log10_uniform_odd_postselection_attempts=log10_rejection_attempts,
        estimated_uniform_odd_quantum_preparations_per_success_scientific=
            f"10^{log10_rejection_attempts:.1f}",
        elapsed_ns_for_classical_modular_reconstruction=elapsed,
        qpu_jobs=0,reversible_quantum_circuit_built=False,
        quantum_speedup_claimed=False)
    print(json.dumps(row,sort_keys=True),flush=True)
    return row

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--widths",nargs="+",type=int,default=[64,128,256,512,1024,2048,4096])
    args=parser.parse_args()
    if not args.widths or any(v<8 or v>4096 for v in args.widths):raise ValueError("width out of bounds")
    for bits in args.widths:sample(bits,bits//2)
    print(json.dumps(dict(event="known_factor_scaling_complete",widths=args.widths,
        all_passed=True,hardware_tested=False,
        conclusion="Known-factor modular recovery works classically at scale, while uniform quantum postselection becomes exponentially unlikely.")),flush=True)

if __name__=="__main__":main()
