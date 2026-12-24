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


# Repeated reversible arithmetic on permuted logical registers.
def gsc_lifetime_audit(w,block,steps):
    import cmath
    rng=random.Random(9207+w+steps)
    n,g=circuit(w,block)
    nr,rg=circuit(w,w)
    work=n-3*w
    refwork=nr-3*w
    mask=(1<<w)-1
    states={rng.randrange(1<<(3*w)):cmath.exp(1j*rng.uniform(-math.pi,math.pi))
            for _ in range(32)}
    scale=math.sqrt(len(states))
    states={x:v/scale for x,v in states.items()}
    reuse=states.copy();fresh=states.copy();reference=states.copy()
    operations=[]
    for t in range(steps):
        # Cycle the roles; each operation actually consumes the previous output.
        ids=[(t+i)%3 for i in range(3)]
        data=[ids[i]*w+j for i in range(3) for j in range(w)]
        def remap(gs,mp):
            return [tuple(mp[i] for i in gate) for gate in gs]
        a=remap(g,data+list(range(3*w,3*w+work)))
        b=remap(g,data+list(range(3*w+t*work,3*w+(t+1)*work)))
        c=remap(rg,data+list(range(3*w,3*w+refwork)))
        def run(gs,ss):
            gs=tuple(gs)
            return {simulate(gs,x):v for x,v in ss.items()}
        reuse=run(a,reuse);fresh=run(b,fresh);reference=run(c,reference)
        assert reuse==fresh==reference
        assert all(x>>(3*w)==0 for x in reuse)
        operations.extend(a)
    assert run(reversed(operations),reuse)==states
    print(json.dumps(dict(audit="GSC_workspace_lifetime",width=w,block=block,
        operations=steps,coherent_branches=len(states),
        exact_stage_equivalence=True,clean_after_each_stage=True,
        roundtrip_fidelity=1.0,reused_workspace=work,
        fresh_workspace=steps*work,monolithic_reused_workspace=refwork,
        logical_gates=len(operations))),flush=True)

if __name__=="__main__":
    for w in (16,24,32):
        for steps in (4,8):
            gsc_lifetime_audit(w,8,steps)


# Compare generic arithmetic block sizes at identical input/output semantics.
def gsc_block_sweep(w):
    rng=random.Random(6031+w)
    inputs=[rng.randrange(1<<(3*w)) for _ in range(32)]
    # Add long carry cases, not just random short carries.
    inputs.extend(((1<<i)-1)|(1<<w) for i in range(1,w+1))
    def logical_depth(gates,n):
        available=[0]*n
        for g in gates:
            d=1+max(available[i] for i in g)
            for i in g:available[i]=d
        return max(available)
    nr,ref=circuit(w,w)
    target=[expected(w,x) for x in inputs]
    assert [simulate(ref,x) for x in inputs]==target
    for b in sorted(set(min(w,k) for k in (4,8,16,32,64,w))):
        n,g=circuit(w,b)
        assert [simulate(g,x) for x in inputs]==target
        inv=tuple(reversed(g))
        assert [simulate(inv,x) for x in target]==inputs
        counts=Counter(len(t)-1 for t in g)
        print(json.dumps(dict(audit="GSC_block_sweep",width=w,block=b,
            cases=len(inputs),workspace=n-3*w,cx=counts[1],ccx=counts[2],
            ideal_logical_depth=logical_depth(g,n),exact=True,
            clean_roundtrip=True)),flush=True)

if __name__=="__main__":
    for w in (16,32,64,128):
        gsc_block_sweep(w)


# Small-instance gate audit on the existing ideal conditioned state.
# Preparation and reflection remain state-model operations; the arithmetic
# compute/uncompute is evaluated on every nonzero basis branch.
def cci_gsc_toy_oracle(w,N,block):
    import cmath
    M=1<<w
    labels=[(p,N*pow(p,-1,M)%M) for p in range(1,M,2)]
    rng=random.Random(5113+w)
    for phase_type in ('uniform','random_complex'):
        phases=[1.0 if phase_type=='uniform' else cmath.exp(1j*rng.uniform(-math.pi,math.pi))
                for p,q in labels]
        inputs={p|(q<<w):v/math.sqrt(len(labels)) for (p,q),v in zip(labels,phases)}
        def run(b):
            g,pos,n=product_program(w,b)
            step=compile_gates(g);back=step[::-1]
            out={}
            for x,v in inputs.items():
                y=apply(step,x)
                p=x&(M-1);q=(x>>w)&(M-1)
                product=(y>>pos)&((1<<(2*w))-1)
                assert product==p*q
                recovered=apply(back,y)
                assert recovered==x
                out[recovered]=(-v if product==N else v)
            return out,n
        ref,nref=run(2*w)
        stitched,n=run(block)
        assert ref==stitched
        initial=sum(abs(v)**2 for x,v in inputs.items() if (x&(M-1))*((x>>w)&(M-1))==N)
        dot=sum(inputs[x].conjugate()*v for x,v in stitched.items())
        amplified={x:2*inputs[x]*dot-v for x,v in stitched.items()}
        prob=sum(abs(v)**2 for x,v in amplified.items() if (x&(M-1))*((x>>w)&(M-1))==N)
        expected_prob=math.sin(3*math.asin(math.sqrt(initial)))**2
        assert abs(prob-expected_prob)<1e-12
        print(json.dumps(dict(audit='CCI_GSC_toy_oracle',width=w,N=N,block=block,
            state=phase_type,branches=len(inputs),initial_probability=initial,
            ideal_one_round=prob,phase_equivalence=True,ancillas_clean=True,
            stitched_product_qubits=n,monolithic_product_qubits=nref,
            state_preparation_and_reflection_modeled=True)),flush=True)

if __name__=='__main__':
    for w,N,b in [(4,143,2),(5,209,4),(8,59989,8)]:
        cci_gsc_toy_oracle(w,N,b)


# Toy CCI diagnostic: measure a live carry nonselectively at each boundary
# checkpoint. No new factoring algorithm; test existing oracle's coherence.
def cci_carry_control(w,N,block):
    M=1<<w
    labels=[(p,N*pow(p,-1,M)%M) for p in range(1,M,2)]
    keys=[p|(q<<w) for p,q in labels]
    g,pos,n=product_program(w,block)
    link=2*w+2*w+(w+1)*2*w
    checkpoints=[i for i,t in enumerate(g) if t[-1]==link]
    histories=[[] for _ in checkpoints]
    raw=compile_gates(g)
    for x in keys:
        y=x;j=0
        for i,(mask,target) in enumerate(raw):
            if y&mask==mask:y^=target
            if j<len(checkpoints) and i==checkpoints[j]:
                histories[j].append((y>>link)&1);j+=1
        assert apply(raw[::-1],y)==x
    marked=[p*q==N for p,q in labels]
    a=1/math.sqrt(len(keys))
    phases=[-a if m else a for m in marked]
    def reflect_prob(v):
        mean=sum(v)/len(v)
        return sum((2*mean-x)**2 for x,m in zip(v,marked) if m)
    base=reflect_prob(phases)
    for i,history in zip(checkpoints,histories):
        groups=[[v if bit==outcome else 0. for v,bit in zip(phases,history)]
                for outcome in (0,1)]
        probs=[sum(v*v for v in group) for group in groups]
        fidelity=sum(p*p for p in probs)
        measured=sum(reflect_prob(group) for group in groups)
        assert abs(sum(probs)-1)<1e-12 and -1e-12<=measured<=1+1e-12
        print(json.dumps(dict(audit='CCI_GSC_carry_control',N=N,width=w,block=block,
            checkpoint=i,outcome_probabilities=probs,phase_state_fidelity=fidelity,
            coherent_ideal_round=base,measured_ideal_round=measured,
            no_postselection=True,reflection_modeled=True)),flush=True)

if __name__=='__main__':
    for w,N,b in [(4,143,2),(5,209,4),(8,59989,8)]:
        cci_carry_control(w,N,b)


# Identify live boundary flags and their nonselective measurement disturbance.
# Diagnostic on the existing small CCI arithmetic states and generic adder.
def gsc_boundary_map(gates,flags,keys,kind,meta,stride=None):
    points=[(i,t[-1]) for i,t in enumerate(gates) if t[-1] in flags]
    histories=[[] for _ in points]
    compiled=compile_gates(gates)
    for x in keys:
        y=x;j=0
        for i,(mask,target) in enumerate(compiled):
            if y&mask==mask:y^=target
            if j<len(points) and i==points[j][0]:
                histories[j].append((y>>points[j][1])&1);j+=1
        assert all((y>>f)&1==0 for f in flags)
    for (i,flag),h in zip(points,histories):
        p=sum(h)/len(h)
        entropy=-sum(x*math.log2(x) for x in (p,1-p) if x>0)
        fid=p*p+(1-p)*(1-p)
        print(json.dumps(dict(audit='GSC_boundary_liveness',kind=kind,**meta,
            boundary=flags.index(flag),gate_index=i,
            arithmetic_row=None if stride is None else i//stride,
            p_one=p,entropy_bits=entropy,nonselective_fidelity=fid,
            correlation_sensitive=0<p<1)),flush=True)

if __name__=='__main__':
    for w in (16,32,64):
        b=8
        n,g=circuit(w,b)
        flags=list(range(3*w,3*w+(w+b-1)//b-1))
        rng=random.Random(2107+w)
        for family in ('random','no_carry'):
            if family=='random':keys=[rng.randrange(1<<(3*w)) for _ in range(128)]
            else:
                # Disjoint operand bits, hence no generated carries.
                keys=[]
                for _ in range(128):
                    a=rng.randrange(1<<w)
                    bval=rng.randrange(1<<w)&~a
                    keys.append(a|(bval<<w))
            keys=list(dict.fromkeys(keys))
            gsc_boundary_map(g,flags,keys,'adder',dict(width=w,block=8,family=family))
    for w,N,b in [(4,143,2),(5,209,4),(8,59989,8)]:
        M=1<<w
        keys=[p|((N*pow(p,-1,M)%M)<<w) for p in range(1,M,2)]
        g,pos,n=product_program(w,b)
        start=2*w+2*w+(w+1)*2*w
        flags=list(range(start,start+(2*w+b-1)//b-1))
        _,adder=circuit(2*w,b)
        gsc_boundary_map(g,flags,keys,'CCI_toy',dict(width=w,N=N,block=b),
                         stride=2*w+len(adder))
