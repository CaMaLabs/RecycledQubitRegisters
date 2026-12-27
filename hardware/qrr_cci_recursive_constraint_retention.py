"""Recursive coherent constraint retention (RCCR) experiment.

Exact phase-matched amplitude transfer into nested arithmetic prefix subspaces.
A previous satisfied prefix is an invariant of the next conditional reflection.
Compare full-prefix re-evaluation, suffix-only logical retention, and coherent
cached prefix syndrome. The last reuses the guard for multiple oracle calls and
is equivalent to the full predicate even outside the invariant support in the
ideal circuit. No measurement/postselection/error-correction claim.
"""
import argparse,math,json,time,functools
import numpy as np
from qiskit import QuantumCircuit
from qiskit.circuit.library import DiagonalGate
import qrr_cci_winning_fez as h
import qrr_cci_winning_reintegration as e
import qrr_cci_reflection_compression as c
from qrr_cci_sparse_verify import sparse

def emit(**d):print(json.dumps(d,default=str),flush=True)
def pad(q,w):
    z=QuantumCircuit(2*w+2);z.compose(q,range(q.num_qubits),inplace=True);return z
def suffix(acc,w,N,start,end):
    f=h.ONE
    for j in range(w+start,w+end):
        f=h.mul(f,acc[j] if N>>j&1 else h.xor(h.ONE,acc[j]))
    return f
def compute(w,f,target):
    q=QuantumCircuit(2*w+2)
    for m in sorted(f):
        bits=[j+1 for j in range(w-2) if m>>j&1]
        if not bits:q.x(target)
        elif len(bits)==1:q.cx(bits[0],target)
        elif len(bits)==2:q.ccx(*bits,target)
        else:q.mcx(bits,target)
    return q
def choose(w,arms):
    return min(arms,key=lambda x:(e.count(x[1],level=3)["cx"],e.count(x[1],level=3)["depth"],x[0]))[1]
def phase_schedule(p):
    if p>=1-1e-13:return []
    theta=math.asin(math.sqrt(p));k=max(0,int(math.floor(math.pi/(4*theta)-.5)))
    u,v=math.cos((2*k+1)*theta),math.sin((2*k+1)*theta)
    if abs(u)<1e-12:return [(math.pi,math.pi)]*k
    a,b=math.cos(theta),math.sin(theta)
    gamma=math.acos(float(np.clip(u*(.5-a*a)/(a*b*v),-1.,1.)))
    phi=float(np.angle(1-u/(a*(a*u+b*v*np.exp(1j*gamma)))))
    init=np.array([a,b],complex);x=np.array([u,v],complex);x[1]*=np.exp(1j*gamma)
    x+=(np.exp(1j*phi)-1)*init*np.vdot(init,x)
    assert abs(x[0])<1e-8,(p,k,gamma,phi,x)
    return [(math.pi,math.pi)]*k+[(gamma,phi)]
def verify_uniform(q,B,w):
    st,peak,gates=sparse(q);M=1<<(w-2);cnt=B.count(B.root,w-3)
    expected={x<<1:1/math.sqrt(cnt) for x in range(M) if B.evaluate(x)}
    overlap=sum(np.conj(v)*st.get(k,0) for k,v in expected.items())
    assert abs(abs(overlap)-1)<1e-8,(w,cnt,overlap)
    err=max(abs(st.get(k,0)-overlap/abs(overlap)*expected.get(k,0)) for k in set(st)|set(expected))
    assert err<1e-8
    return dict(count=cnt,max_amplitude_error=float(err),leakage_probability=float(sum(abs(a)**2 for k,a in st.items() if k not in expected)),peak=peak,executed_logical_gates=gates)
def verify_same(q1,q2):
    a,_,_=sparse(q1);b,_,_=sparse(q2)
    overlap=sum(np.conj(v)*b.get(k,0) for k,v in a.items())
    if abs(overlap)<1e-12:return 1.
    return float(max(abs(b.get(k,0)-overlap/abs(overlap)*a.get(k,0)) for k in set(a)|set(b)))
def audit(w,N):
    start=time.monotonic();qq,acc,_,classical=h.polynomials(w,N);M=1<<(w-2)
    prefix={i:suffix(acc,w,N,0,i) for i in range(w+1)}
    B={i:c.Diagram(prefix[i],w-2) for i in range(w+1)}
    cnt={i:B[i].count(B[i].root,w-3) for i in range(w+1)}
    assert cnt[0]==M and cnt[w]==2 and all(cnt[i]>=cnt[i+1] for i in range(w))
    @functools.lru_cache(None)
    def phase(f,angle):
        angle=float(angle)
        if abs(abs(angle)-math.pi)<1e-9:return pad(h.phase(w,f),w)
        D=c.Diagram(f,w-2);z=QuantumCircuit(2*w+2)
        z.append(DiagonalGate([np.exp(1j*angle*D.evaluate(x)) for x in range(M)]),range(1,w-1))
        u=compute(w,f,2*w+1);a=u.copy();a.p(angle,2*w+1);a.compose(u.inverse(),inplace=True)
        return choose(w,[("diagonal",z),("clean_ancilla",a)])
    zero=h.anf([1]+[0]*(M-1),w-2)
    @functools.lru_cache(None)
    def prep(i):
        if i==0:return pad(h.init(w),w)
        a=1/math.sqrt(cnt[i]);arms=[]
        for method in ("mux","mobius","isometry"):
            q=c.weighted_prep(w,B[i],a,0.,method)
            c.verify_prep(q,B[i].weights(a,0.),w)
            arms.append((method,pad(q,w)))
        return choose(w,arms)
    @functools.lru_cache(None)
    def mixer(i,angle):
        P=prep(i);z=P.inverse();z.compose(phase(zero,angle),inplace=True);z.compose(P,inplace=True);return z
    @functools.lru_cache(None)
    def restricted_polys(prev,end):
        # The previous exact prefix is an invariant. Outside that support
        # the next Boolean phase function is unconstrained ("don't care").
        # Select inexpensive ANF representations by GF(2) elimination on
        # symbolic carry constraints restricted to the feasible subspace.
        support=[x for x in range(M) if B[prev].evaluate(x)]
        goal=sum(int(B[end].evaluate(x))<<j for j,x in enumerate(support))
        cols={m:sum(int((x&m)==m)<<j for j,x in enumerate(support)) for m in range(M)}
        variants={prefix[end],suffix(acc,w,N,prev,end)}
        for order in (sorted(cols,key=lambda m:(m.bit_count(),m)),
                      sorted(cols,key=lambda m:(m.bit_count(),-m)),
                      sorted(cols,key=lambda m:(m.bit_count(),-cols[m].bit_count(),m))):
            basis={}
            for m in order:
                v=cols[m]; coeff=1<<m
                while v and (v.bit_length()-1) in basis:
                    a,b=basis[v.bit_length()-1];v^=a;coeff^=b
                if v:basis[v.bit_length()-1]=(v,coeff)
            v=goal; coeff=0
            while v:
                a,b=basis[v.bit_length()-1];v^=a;coeff^=b
            poly=frozenset(m for m in range(M) if (coeff>>m)&1)
            variants.add(poly)
        for poly in variants:
            assert all((sum((x&m)==m for m in poly)%2)==int(B[end].evaluate(x)) for x in support)
        return tuple(sorted(variants,key=lambda p:(len(p),tuple(sorted(p)))))
    @functools.lru_cache(None)
    def restricted_phase(prev,end,gamma):
        # Include full oracle and suffix oracle as candidates; this
        # automatically falls back if conditional synthesis costs more.
        return choose(w,[(str(sorted(p)),phase(p,gamma)) for p in restricted_polys(prev,end)])
    def stage(prev,end,mode,angles):
        q=QuantumCircuit(2*w+2);f=suffix(acc,w,N,prev,end);guard=mode=="guarded_retained" and prev>0
        flag=compute(w,prefix[prev],2*w) if guard else None
        if flag is not None:q.compose(flag,inplace=True)
        for gamma,phi in angles:
            if guard:
                # The accepted-prefix flag remains valid across the WHOLE
                # prefix-restricted mixer, even if its internal gates
                # temporarily change the direct factor coordinates.
                temp=compute(w,f,2*w+1)
                q.compose(temp,inplace=True);q.cp(gamma,2*w,2*w+1);q.compose(temp.inverse(),inplace=True)
            elif mode=="conditional_sparse":q.compose(restricted_phase(prev,end,gamma),inplace=True)
            else:q.compose(phase(prefix[end] if mode=="full_recheck" else f,gamma),inplace=True)
            q.compose(mixer(prev,phi),inplace=True)
        if flag is not None:q.compose(flag.inverse(),inplace=True)
        return q
    def run(s,mode,verify=True):
        q=prep(0).copy();prev=0;steps=[];queries=0
        for end in s:
            p=cnt[end]/cnt[prev];angles=phase_schedule(p)
            q.compose(stage(prev,end,mode,angles),inplace=True)
            v=verify_uniform(q,B[end],w) if verify else {}
            steps.append(dict(previous=prev,end=end,conditional_success_before=p,angles=angles,**v));queries+=len(angles)
            prev=end
        q.compose(pad(h.readout(w,qq),w),inplace=True)
        st,peak,_=sparse(q);hit=0.
        for z,a in st.items():
            assert z>>(2*w)==0
            x=z&((1<<w)-1);y=(z>>w)&((1<<w)-1)
            if x*y==N and x>1 and y>1:hit+=abs(a)**2
        assert abs(hit-1)<1e-8,(w,N,mode,s,hit)
        return q,dict(stages=steps,success=float(hit),oracle_uses=queries,peak=peak)
    # Control: exact-phase ordinary Grover uses identical full oracle,
    # final readout, native basis and compiler, and the same analytic phases.
    G,gm=run((w,),"conditional_sparse");gc=e.count(G,level=3);gr=e.count(G,topology=True,level=3)
    emit(kind="control",N=N,width=w,exact_grover=gc,exact_grover_linear=gr,**gm,counts=cnt,classical_synthesis_seconds=classical)
    seqs={tuple(sorted(set([w//2,w]))),tuple(sorted(set([w//3,2*w//3,w]))),tuple(sorted(set([max(1,w//2-1),w//2,w])))}
    # Select one non-saturated prefix by analytic estimated query savings,
    # not by evaluating target factor identities.
    options=[i for i in range(1,w) if 2<cnt[i]<M]
    if options:
        x=min(options,key=lambda i:(len(phase_schedule(cnt[i]/M))+len(phase_schedule(2/cnt[i])),i))
        seqs.add((x,w))
    rows=[]
    for s in sorted(seqs):
        if any(i<=0 for i in s):continue
        ar=[]
        for mode in ("full_recheck","logical_suffix_reuse","guarded_retained","conditional_sparse"):
            q,meta=run(s,mode);cost=e.count(q,level=3);route=e.count(q,topology=True,level=3)
            ar.append(dict(mode=mode,compiled=cost,linear=route,**meta))
        row=dict(kind="nested_reinforcement",N=N,width=w,schedule=s,counts=cnt,arms=ar,exact_grover=gc,exact_grover_linear=gr,simulator_only=True)
        emit(**row);rows.append(row)
    # Deliberately violate the earlier accepted-prefix invariant before
    # a stage by starting from uniform all-p. This is a logical stress
    # test, not a hardware-noise model. Cached coherent guard must still
    # match the full predicate, while unguarded suffix may not.
    prev=w//2;angles=[(math.pi,math.pi)]
    q0=prep(0)
    # Pick a genuinely distinguishing prefix pair when available.
    pairs=[(i,j) for i in range(1,w) for j in range(i+1,w+1) if any(c.Diagram(suffix(acc,w,N,i,j),w-2).evaluate(x) and not B[i].evaluate(x) for x in range(M))]
    prev,end=pairs[0] if pairs else (prev,w)
    a=q0.compose(stage(prev,end,"full_recheck",angles));b=q0.compose(stage(prev,end,"guarded_retained",angles));z=q0.compose(stage(prev,end,"logical_suffix_reuse",angles))
    err=verify_same(a,b);bad=verify_same(a,z);assert err<1e-8,(N,err)
    emit(kind="guard_stress",N=N,width=w,previous_prefix=prev,end_prefix=end,guarded_full_equivalence=err,unguarded_full_difference=bad,interpretation="coherent guard handles pre-existing out-of-prefix amplitude, not future hardware errors")
    emit(kind="summary",N=N,width=w,rows=len(rows),wall_seconds=time.monotonic()-start,simulator_only=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--width",type=int,required=True);p.add_argument("--N",type=int,required=True);a=p.parse_args();audit(a.width,a.N)
