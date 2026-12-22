#!/usr/bin/env python3
"""Exact 16-bit boundary-stitching amplifier audit (no hardware submission).

Candidate factors are independent uniform odd 8-bit registers, NOT known
factor constants. Windows are overlapping bits of their exact schoolbook
product, including carries from all lower product columns. An equivalent
reversible compute/phase/uncompute phase oracle exists; gate-level synthesis
and physical qubit recycling are NOT implemented here.

Nested reflection about the prepared prior state is simulated exactly as
2|psi><psi|-I; physical cost counts A_{j-1}, its inverse, and the central
uniform-reflection each time. This prevents reporting free reflections.
One final readout; no postselection, no hardware, no claimed speedup.
"""
from __future__ import annotations
import argparse,collections,json,math
import numpy as np
BITS=8
ODD=np.arange(1,1<<BITS,2,dtype=np.int64)
P=np.repeat(ODD,len(ODD));Q=np.tile(ODD,len(ODD))
PRODUCT=P*Q;COUNT=len(PRODUCT)
WINDOWS=((0,6),(4,10),(8,14),(12,16))
SCHEDULES=((1,1,1,1),(2,1,1,1),(3,1,1,1),(4,1,1,1),
           (4,2,1,1),(4,2,2,1),(4,2,2,2))

def mask(N,lo,hi):
    return ((PRODUCT>>lo)&((1<<(hi-lo))-1))==((N>>lo)&((1<<(hi-lo))-1))

def terms_below(hi):
    return sum(i+j<hi for i in range(BITS) for j in range(BITS))

def column_carry_check(p,q,lo,hi):
    lower=sum((((p>>i)&1)*((q>>j)&1))<<(i+j)
              for i in range(BITS) for j in range(BITS) if i+j<lo)
    incoming=lower>>lo
    current=sum((((p>>i)&1)*((q>>j)&1))<<(i+j-lo)
                for i in range(BITS) for j in range(BITS) if lo<=i+j<hi)
    combined=incoming+current
    assert (combined&((1<<(hi-lo))-1))==((p*q>>lo)&((1<<(hi-lo))-1))
    return incoming,combined>>(hi-lo)

def boundary_audit(N):
    exact=(PRODUCT==N)
    assert np.any(exact)
    survivors=np.ones(COUNT,dtype=bool)
    rows=[]
    for lo,hi in WINDOWS:
        m=mask(N,lo,hi)
        assert np.all(m[exact])
        survivors &= m
        rows.append(dict(window=[lo,hi],matching_window=int(m.sum()),
                         surviving_cumulative=int(survivors.sum()),
                         lower_column_terms=terms_below(lo),
                         required_partial_terms=terms_below(hi)))
    assert np.array_equal(survivors,exact)
    for p,q in zip(P,Q):
        for lo,hi in WINDOWS:column_carry_check(int(p),int(q),lo,hi)
    pairs=[(int(p),int(q)) for p,q in zip(P[exact],Q[exact])]
    print(json.dumps(dict(event="window_boundary_validation",N=N,
        correct_factor_pairs=pairs,search_space=COUNT,windows=rows,
        exact_product_from_stitched_overlaps=True,
        independently_checked_column_carries=COUNT*len(WINDOWS))),flush=True)

def run(N,schedule,nested):
    v=np.ones(COUNT)/math.sqrt(COUNT)
    previous_cost=collections.Counter()
    target=(PRODUCT==N)
    for (lo,hi),rounds in zip(WINDOWS,schedule):
        chosen=mask(N,lo,hi)
        preceding=v.copy()
        for _ in range(rounds):
            v[chosen]*=-1
            if nested:
                v=2*np.dot(preceding,v)*preceding-v
            else:
                v=2*np.mean(v)-v
        cost=collections.Counter({f"oracle_{lo}_{hi}":rounds,
                                  "uniform_reflections":rounds})
        if nested:
            cost.update({key:2*rounds*value for key,value in previous_cost.items()})
        previous_cost=previous_cost+cost
    assert abs(float(np.dot(v,v))-1)<1e-9
    calls={key:value for key,value in previous_cost.items() if key.startswith("oracle_")}
    weighted=sum(qty*terms_below(int(key.split("_")[-1]))
                 for key,qty in calls.items())
    return dict(event="boundary_amplification_test",N=N,
        method="nested" if nested else "sequential_global",schedule=list(schedule),
        exact_factor_probability=float(np.dot(v[target],v[target])),
        logical_oracle_calls=sum(calls.values()),
        oracle_calls_by_window=calls,
        global_diffusion_calls=previous_cost["uniform_reflections"],
        weighted_schoolbook_partial_product_term_proxy=weighted,
        one_final_measurement=True,zero_postselection=True,
        exact_amplitude_simulation=True,unitary_circuit_synthesized=False)

def grover(N,rounds):
    marked=int(np.count_nonzero(PRODUCT==N))
    theta=math.asin(math.sqrt(marked/COUNT))
    return dict(rounds=rounds,p=math.sin((2*rounds+1)*theta)**2,
                oracle_calls=rounds,partial_product_term_proxy=64*rounds)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--N",type=int,default=59989)
    args=ap.parse_args();N=args.N
    if N<1000 or N>65535 or N%2==0 or not np.any(PRODUCT==N):
        raise ValueError("target must be a representable odd 16-bit product")
    boundary_audit(N)
    results=[]
    for nested in (False,True):
        for schedule in SCHEDULES:
            row=run(N,schedule,nested)
            results.append(row)
            print(json.dumps(row,sort_keys=True),flush=True)
    best_n=max((x for x in results if x["method"]=="nested"),
               key=lambda x:x["exact_factor_probability"])
    best_s=max((x for x in results if x["method"]=="sequential_global"),
               key=lambda x:x["exact_factor_probability"])
    full=next((grover(N,r) for r in range(121) if grover(N,r)["p"]>=.99),None)
    assert full
    print(json.dumps(dict(event="boundary_amplification_summary",N=N,
        best_nested=best_n,best_sequential=best_s,
        full_grover_first_99=full,baseline_first_round=grover(N,1),
        hardware_runs=0,actual_native_gates_measured=False,
        reusable_quantum_scratch_implemented=False,
        takeaway="Nested amplitude preparation can boost probability but pays recursive reflection cost.",
        speedup_claimed=False),sort_keys=True),flush=True)

if __name__=="__main__":main()
