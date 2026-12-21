#!/usr/bin/env python3
"""N=143/209 quantum carry-condition scaling: real reversible multiplier circuits.

Candidate odd factors p and q are prepared in uniform superposition. A public
schoolbook multiplication circuit computes the product coherently by ripple
carries. Low-bits-only checks are marked with an exact reversible phase oracle,
uncomputed, and Grover amplified. Results are compared with a plain circuit,
and full-product oracles are BUILT for width/gate accounting only, not executed
by default. This is a simulator feasibility study, not Shor or a speedup.

No factors are wired into the oracle. Known factoring outputs are used ONLY
for independent post-run validation. No IBM submission path.
"""
import argparse,json,math
from qiskit import QuantumCircuit,QuantumRegister,ClassicalRegister,transpile
from qiskit_aer import AerSimulator

SIZES={143:(4,4),209:(4,5)}
def config(N):
    pbits,qbits=SIZES[N]
    cand=(pbits-1)+(qbits-1)
    return pbits,qbits,cand,(N.bit_length())

def factor(bits,pbits,qbits):
    a=pbits-1
    p=1+sum(bits[i]<<(i+1) for i in range(a))
    q=1+sum(bits[a+j]<<(j+1) for j in range(qbits-1))
    return p,q

def ops_for(pbits,qbits,width):
    a=pbits-1
    terms=[(0,())]
    terms += [(i+1,(i,)) for i in range(a)]
    terms += [(j+1,(a+j,)) for j in range(qbits-1)]
    terms += [(i+j+2,(i,a+j)) for i in range(a) for j in range(qbits-1)]
    seq=[]
    for power,controls in terms:
        if power>=width:continue
        # Ripple carry high-to-low, testing old carry bit values.
        for j in range(width-1,power,-1):
            seq.append((controls,tuple(range(power,j)),j))
        seq.append((controls,(),power))
    return seq

def apply_mult(qc,unknown,product,seq,undo=False):
    qs=list(unknown)
    for term,carry,target in reversed(seq) if undo else seq:
        ctrls=[qs[j] for j in term]+[product[k] for k in carry]
        dest=product[target]
        if not ctrls:qc.x(dest)
        elif len(ctrls)==1:qc.cx(ctrls[0],dest)
        else:qc.mcx(ctrls,dest)

def compare(qc,product,phase,w,target):
    for k in range(w):
        if not ((target>>k)&1):qc.x(product[k])
    qc.mcx(list(product[:w]),phase)
    for k in range(w):
        if not ((target>>k)&1):qc.x(product[k])

def diffuse(qc,unknown):
    qc.h(unknown);qc.x(unknown)
    qc.h(unknown[-1])
    qc.mcx(list(unknown[:-1]),unknown[-1])
    qc.h(unknown[-1]);qc.x(unknown);qc.h(unknown)

def build(N,arm,width=4,rounds=2,measure=True):
    pb,qb,m,product_width=config(N)
    unknown=QuantumRegister(m,"candidate")
    product=QuantumRegister(product_width,"product")
    phase=QuantumRegister(1,"phase")
    qc=QuantumCircuit(unknown,product,phase,name=f"N{N}_{arm}")
    qc.h(unknown)
    oracle_width=width if arm=="carry" else product_width
    if arm!="plain":
        qc.x(phase[0]);qc.h(phase[0])
        seq=ops_for(pb,qb,oracle_width)
        for _ in range(rounds):
            apply_mult(qc,unknown,product,seq)
            compare(qc,product,phase[0],oracle_width,N)
            apply_mult(qc,unknown,product,seq,True)
            diffuse(qc,unknown)
    if measure:
        apply_mult(qc,unknown,product,ops_for(pb,qb,product_width))
        bits=ClassicalRegister(m+product_width,"readout")
        qc.add_register(bits)
        qc.measure(unknown,bits[:m])
        qc.measure(product,bits[m:])
    return qc

def exact_basis_test(N):
    pb,qb,m,w=config(N)
    seq=ops_for(pb,qb,w)
    count=0;hits=[]
    for candidate in range(1<<m):
        bits=tuple((candidate>>j)&1 for j in range(m))
        p,q=factor(bits,pb,qb)
        product=0
        for term,carry,dest in seq:
            if all(bits[z] for z in term) and all(product&(1<<z) for z in carry):
                product ^=1<<dest
        assert product==p*q,(N,p,q,product)
        for term,carry,dest in reversed(seq):
            if all(bits[z] for z in term) and all(product&(1<<z) for z in carry):
                product ^=1<<dest
        assert product==0,(N,p,q,"uncompute")
        if p*q==N:hits.append((p,q))
        count+=1
    return count,hits

def evaluate_counts(N,arm,counts,shots,width):
    pb,qb,m,w=config(N)
    accepted=0;exact=0;mismatch=0;hist={}
    for raw,n in counts.items():
        raw=raw.replace(" ","")
        assert len(raw)==m+w
        vals=[int(raw[m+w-1-j]) for j in range(m+w)]
        p,q=factor(vals[:m],pb,qb)
        observed=sum(vals[m+j]<<j for j in range(w))
        if observed!=p*q:mismatch+=int(n)
        if observed%(1<<width)==N%(1<<width):accepted+=int(n)
        if observed==N and p*q==N:exact+=int(n)
        if p*q==N:hist[f"{p}x{q}"]=hist.get(f"{p}x{q}",0)+int(n)
    return dict(event="measurement",N=N,arm=arm,shots=shots,
                low_boundary_hits=accepted,low_boundary_rate=accepted/shots,
                verified_factor_hits=exact,exact_factor_rate=exact/shots,
                arithmetic_readout_mismatches=mismatch,correct_factor_histogram=hist,
                quantum_advantage_claimed=False)

def gate_stats(qc):
    return dict(qubits=qc.num_qubits,logical_depth=qc.depth(),logical_size=qc.size(),
                mcx=int(qc.count_ops().get("mcx",0)),
                ccx=int(qc.count_ops().get("ccx",0)),
                count_ops={str(k):int(v) for k,v in qc.count_ops().items()})

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--n",type=int,choices=tuple(SIZES),required=True)
    ap.add_argument("--shots",type=int,default=512)
    ap.add_argument("--boundary-bits",type=int,default=4)
    ap.add_argument("--rounds",type=int,default=2)
    ap.add_argument("--resources-only",action="store_true")
    args=ap.parse_args()
    N=args.n;pb,qb,m,w=config(N)
    if not 128<=args.shots<=4096:raise ValueError("shots 128..4096")
    if not 2<=args.boundary_bits<=w:raise ValueError("boundary width invalid")
    if not 0<=args.rounds<=5:raise ValueError("rounds 0..5")
    tests,hits=exact_basis_test(N)
    print(json.dumps(dict(event="exhaustive_arithmetic_validation",N=N,
       basis_cases=tests,forward_uncompute_pass=True,verification_factors=hits)),flush=True)
    candidates=[factor(tuple((k>>j)&1 for j in range(m)),pb,qb)
                for k in range(1<<m)]
    marked=sum(p*q%(1<<args.boundary_bits)==N%(1<<args.boundary_bits) for p,q in candidates)
    exact=len(hits)
    print(json.dumps(dict(event="public_constraint_statistics",N=N,
       candidates=len(candidates),low_constraint_marked=marked,
       exact_factors=exact,ideal_plain_exact_rate=exact/len(candidates),
       ideal_low_grover_success=math.sin((2*args.rounds+1)*math.asin(math.sqrt(marked/len(candidates))))**2,
       ideal_conditional_exact_given_low=exact/marked)),flush=True)
    circuits=[build(N,"plain"),build(N,"carry",args.boundary_bits,args.rounds)]
    full=build(N,"full",w,1,measure=False)
    # Full has one marking/diffuser loop, whereas low uses 'rounds' loops.
    for name,qc in zip(("plain","carry","full_one_oracle_iteration"),circuits+[full]):
        print(json.dumps(dict(event="circuit_resources",N=N,arm=name,**gate_stats(qc))),flush=True)
    if args.resources_only:return
    sim=AerSimulator(seed_simulator=209143,method="matrix_product_state")
    compiled=transpile(circuits,sim,optimization_level=1)
    result=sim.run(compiled,shots=args.shots).result()
    for i,arm in enumerate(("plain","carry")):
        print(json.dumps(evaluate_counts(N,arm,result.get_counts(i),args.shots,args.boundary_bits)),flush=True)

if __name__=="__main__":main()
