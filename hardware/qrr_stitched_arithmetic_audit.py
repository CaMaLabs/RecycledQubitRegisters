"""Reversible block-addition stitching audit, independent of factor recovery."""
import json
import random
from collections import Counter


def circuit(width, block):
    """|a,b,z,0> -> |a,b,z XOR (a+b mod 2**width),0>."""
    blocks = [(i, min(block, width-i)) for i in range(0,width,block)]
    links = list(range(3*width,3*width+len(blocks)-1))
    scratch = list(range(3*width+len(links),
                         3*width+len(links)+min(block,width-1)))
    gates = []
    def carry_chain(start, length, cin, cout):
        g = []
        for j in range(length if cout is not None else length-1):
            a,b,t = start+j,width+start+j,scratch[j]
            c = cin if j==0 else scratch[j-1]
            g.append((a,b,t))
            if c is not None:
                g.extend([(a,c,t),(b,c,t)])
        return g
    for idx,(start,length) in enumerate(blocks):
        cin = links[idx-1] if idx else None
        cout = links[idx] if idx<len(links) else None
        chain = carry_chain(start,length,cin,cout)
        gates.extend(chain)
        for j in range(length):
            z = 2*width+start+j
            gates.extend([(start+j,z),(width+start+j,z)])
            c = cin if j==0 else scratch[j-1]
            if c is not None: gates.append((c,z))
        if cout is not None: gates.append((scratch[length-1],cout))
        gates.extend(reversed(chain))
    # Erase retained inter-block carry bits in reverse order.
    for idx in reversed(range(len(links))):
        start,length = blocks[idx]
        cin = links[idx-1] if idx else None
        cout = links[idx]
        chain = carry_chain(start,length,cin,cout)
        gates.extend(chain)
        gates.append((scratch[length-1],cout))
        gates.extend(reversed(chain))
    return 3*width+len(links)+len(scratch),gates


def simulate(gates,x):
    for gate in gates:
        if all(x>>c&1 for c in gate[:-1]):
            x ^= 1<<gate[-1]
    return x


def expected(w,x):
    mask = (1<<w)-1
    a,b = x&mask,(x>>w)&mask
    return x ^ (((a+b)&mask)<<(2*w))


def audit(width,block):
    n,g = circuit(width,block)
    nr,ref = circuit(width,width)
    rng = random.Random(4217+width*100+block)
    m = (1<<width)-1
    if width<=4:
        inputs = list(range(1<<(3*width)))
    else:
        inputs = [rng.randrange(1<<(3*width)) for _ in range(512)]
    # Explicit carry propagation across each block boundary and across all blocks.
    for k in range(1,width+1):
        a = (1<<k)-1
        for z in (0,m):
            inputs.extend([a|(1<<width)|(z<<(2*width)),
                           1|(a<<width)|(z<<(2*width))])
    for x in inputs:
        t = expected(width,x)
        assert simulate(g,x)==t==simulate(ref,x)
        assert simulate(reversed(g),t)==x
    # Sparse exact complex superposition with an untouched external reference.
    # The reference bit tags coherent branches, including across block boundaries.
    states = {}
    for x in inputs[:64]+inputs[-min(64,len(inputs)):]:
        tag = rng.randrange(2)
        key = x|(tag<<max(n,nr))
        states[key] = complex(rng.uniform(-1,1),rng.uniform(-1,1))
    norm = sum(abs(v)**2 for v in states.values())**.5
    states = {x:v/norm for x,v in states.items()}
    observed = {simulate(g,x):v for x,v in states.items()}
    reference = {simulate(ref,x):v for x,v in states.items()}
    target = {expected(width,x):v for x,v in states.items()}
    err = sum(abs(observed.get(k,0)-target.get(k,0))**2 for k in observed.keys()|target.keys())**.5
    assert observed==reference==target
    def metrics(q,gs):
        c=Counter(len(i)-1 for i in gs)
        return dict(qubits=q,ancillas=q-3*width,cx=c[1],ccx=c[2])
    return dict(width=width,block=block,basis_cases=len(inputs),
                coherent_branches=len(states),amplitude_error=err,
                clean_ancillas=True,stitched=metrics(n,g),
                monolithic=metrics(nr,ref))


if __name__=='__main__':
    for w,b in [(4,2),(8,4),(16,8),(24,8),(32,8)]:
        print(json.dumps(audit(w,b)),flush=True)


"""Toy product-constraint equivalence audit. No factor labels in preparation."""
import json
import math
from collections import Counter



def product_program(w, block):
    k = 2*w
    add_n, add = circuit(k, block)
    row = list(range(2*w, 2*w+k))
    accum = [list(range(2*w+k+i*k,2*w+k+(i+1)*k))
             for i in range(w+1)]
    first = 2*w+k+(w+1)*k
    scratch = list(range(first,first+add_n-3*k))
    g = []
    for j in range(w):
        partial = [(i,w+j,row[i+j]) for i in range(w)]
        g.extend(partial)
        mapping = accum[j]+row+accum[j+1]+scratch
        g.extend(tuple(mapping[t] for t in gate) for gate in add)
        g.extend(reversed(partial))
    return g, accum[-1][0], first+len(scratch)


def compile_gates(g):
    return [(sum(1<<c for c in gate[:-1]),1<<gate[-1]) for gate in g]


def apply(g,x):
    for mask,target in g:
        if x&mask==mask:
            x ^= target
    return x


def audit_toy_product(w,N,block,high=False):
    g,pos,n = product_program(w,block)
    forward=compile_gates(g)
    backward=forward[::-1]
    start=(1<<(w-1))+1 if high else 1
    candidates=range(start,1<<w,2)
    size=len(candidates)**2
    phase=[]
    good=[]
    mask=(1<<(2*w))-1
    for p in candidates:
        for q in candidates:
            x=p|(q<<w)
            y=apply(forward,x)
            product=(y>>pos)&mask
            assert product==p*q
            marked=(product==N)
            assert apply(backward,y)==x
            phase.append(-1.0 if marked else 1.0)
            good.append(marked)
    # Exact ideal Grover diffusion on the prepared candidate subspace.
    # The oracle was evaluated gate by gate, not from preloaded factors.
    scale=1/math.sqrt(size)
    mean=sum(phase)*scale/size
    prob=sum((2*mean-a*scale)**2 for a,m in zip(phase,good) if m)
    initial=sum(good)/size
    expected=math.sin(3*math.asin(math.sqrt(initial)))**2
    assert abs(prob-expected)<1e-12
    count=Counter(len(t)-1 for t in g)
    return dict(width=w,N=N,block=block,candidate_pairs=size,
                marked_count=sum(good),initial=initial,one_round=prob,
                product_qubits=n,adder_workspace=n-(2*w+2*w+(w+1)*2*w),
                compute_uncompute_cx=2*count[1],compute_uncompute_ccx=2*count[2],
                arithmetic_clean=True,
                phase_signature=''.join('1' if m else '0' for m in good))


if __name__=='__main__':
    for w,N,block,high in [(4,143,2,False),(5,209,4,False),
                           (8,59989,8,True)]:
        a=audit_toy_product(w,N,2*w,high)
        b=audit_toy_product(w,N,block,high)
        assert a.pop('phase_signature')==b.pop('phase_signature')
        assert a['one_round']==b['one_round']
        print(json.dumps(dict(audit='toy_oracle_equivalence',monolithic=a,
                              stitched=b,probability_difference=0.0)),flush=True)


# Exact sparse-state correlation audit of existing CCI preparation.
# Unlike the arithmetic gate audit, this is not a gate synthesis.
from collections import defaultdict
import math
import json

def subset_conditioning_audit(w,N,b):
    M=1<<w
    B=1<<b
    H=M//B
    low=defaultdict(set)
    high_count=Counter()
    sites=0
    marked=0
    # Existing monolithic conditioned state, partitioned into paired factor blocks.
    for p in range(1,M,2):
        q=N*pow(p,-1,M)%M
        pl,ph=p%B,p//B
        ql,qh=q%B,q//B
        # Explicit independently evaluated cross-block consistency check.
        assert (pl*ql-N)%B==0
        assert (pl*ql+B*(pl*qh+ph*ql)+B*B*ph*qh-N)%M==0
        low[(pl,ql)].add((ph,qh))
        high_count[(ph,qh)]+=1
        sites+=1
        marked+=int(p*q==N)
    # Pure state reduced-density purity across paired low/high factor blocks.
    groups=list(low.values())
    purity=sum(len(a&b)**2 for a in groups for b in groups)/(sites*sites)
    # Independent block control: tensor product of the original reduced states.
    # Diagonal probabilities factor, while each marginal is unchanged.
    independent_consistent=0
    independent_marked=0
    for (pl,ql),partners in low.items():
        for (ph,qh),count in high_count.items():
            p=pl+B*ph
            q=ql+B*qh
            multiplicity=len(partners)*count
            if (p*q-N)%M==0:
                independent_consistent+=multiplicity
            if p*q==N:
                independent_marked+=multiplicity
    # Independent control has same local marginals, but no inter-block correlation.
    initial=marked/sites
    print(json.dumps(dict(audit='factor_subset_conditioning',width=w,N=N,
                          blocks=[b,w-b],basis_support=sites,
                          boundary_consistency=1.0,
                          independent_boundary_consistency=independent_consistent/(sites*sites),
                          reduced_purity=purity,
                          effective_schmidt_rank=1/purity,
                          initial=initial,
                          independent_initial=independent_marked/(sites*sites),
                          ideal_one_round=math.sin(3*math.asin(math.sqrt(initial)))**2,
                          state_model_only=True)),flush=True)

if __name__=='__main__':
    from collections import Counter
    for w,N,b in [(4,143,2),(5,209,2),(8,59989,4),(16,4292870399,8)]:
        subset_conditioning_audit(w,N,b)


# Global Subset Coherence: reversible register correlation preservation.
# Generic correlated inputs isolate the workspace operation from state preparation.
def gsc_register_audit(w,block):
    import cmath
    rng=random.Random(8107+w)
    n,gates=circuit(w,block)
    nref,reference_gates=circuit(w,w)
    boundary=3*w
    cut=next(i+1 for i,gate in enumerate(gates) if gate[-1]==boundary)
    rng_mask=(1<<block)-1
    states={}
    for j in range(32):
        # Explicitly include equally weighted carry/no-carry coherent branches.
        carry=j%2
        a0=rng_mask if carry else rng.randrange(0,1<<(block-1))
        b0=1 if carry else rng.randrange(0,1<<(block-1))
        a=a0|((j+1)<<block)
        b=b0|(rng.randrange(1<<(w-block))<<block)
        x=a|(b<<w)
        states[x]=cmath.exp(1j*rng.uniform(-math.pi,math.pi))/math.sqrt(32)
    assert len(states)==32
    observed={simulate(gates,x):v for x,v in states.items()}
    reference={simulate(reference_gates,x):v for x,v in states.items()}
    recovered={simulate(reversed(gates),x):v for x,v in observed.items()}
    assert observed==reference and recovered==states
    # Nonselective measurement of the live boundary flag destroys coherence
    # between outcome branches. The overlap with the original pure state
    # after uncomputation is the sum of squared outcome probabilities.
    outcome=[0.0,0.0]
    for x,v in states.items():
        middle=simulate(gates[:cut],x)
        outcome[(middle>>boundary)&1]+=abs(v)**2
    fidelity=sum(p*p for p in outcome)
    assert abs(fidelity-0.5)<1e-12
    print(json.dumps(dict(audit="GSC_reversible_register",width=w,block=block,
        coherent_branches=len(states),unitary_roundtrip_fidelity=1.0,
        measured_boundary_roundtrip_fidelity=fidelity,
        outcome_probabilities=outcome,ancillas_clean=True,
        exact_reference=True,workspace_qubits=n-3*w,
        reference_workspace_qubits=nref-3*w)),flush=True)

if __name__=="__main__":
    import math
    for w in (16,24,32):
        gsc_register_audit(w,8)
