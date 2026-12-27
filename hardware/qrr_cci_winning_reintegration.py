"""Restore original CCI recursive boundary schedule; matched CABR/GSC controls.

For bounded widths only; probabilities from exact grouped state evolution, not
hardware. Every competing search receives identical candidate domain, preparation
and predicate family. Large-width synthesis resource counts are component sums.
"""
import argparse, functools, hashlib, json, math, random, time
from pathlib import Path
import numpy as np
from qiskit import QuantumCircuit, transpile
from qiskit.circuit.library import CDKMRippleCarryAdder, RCCXGate
from qiskit.transpiler import CouplingMap

# Load the pinned implementation's definitions without launching its benchmark.
pinned=Path(__file__).with_name("qrr_cci_integrated_cost.py")
raw=pinned.read_text()
ns={}
exec(compile(raw.split("for w,N in [(4,143)")[0],str(pinned),"exec"),ns)
old_prep=ns["prep"];old_phase=ns["phase_oracle"];old_stitched=ns["stitched"];old_flat=ns["flat"]
SEED=2065
BASIS=["rz","sx","x","cx"]
def emit(**x): print(json.dumps(x,default=str),flush=True)
def count(q,topology=False,level=1):
    kwargs=dict(basis_gates=BASIS,optimization_level=level,seed_transpiler=SEED,approximation_degree=1.)
    if topology:
        kwargs.update(coupling_map=CouplingMap.from_line(q.num_qubits,bidirectional=True),routing_method="sabre")
    t=transpile(q,**kwargs)
    return dict(cx=int(t.count_ops().get("cx",0)),depth=t.depth(),qubits=t.num_qubits)
def mark(n,bits,pattern,anc=(),chain=False):
    q=QuantumCircuit(n)
    for i,b in enumerate(bits):
        if not (pattern>>i)&1:q.x(b)
    if len(bits)==1:q.z(bits[0])
    elif chain:
        if len(bits)==2:q.cz(*bits)
        else:
            assert len(anc)>=len(bits)-2
            made=[];cur=bits[0]
            for j,b in enumerate(bits[1:-1]):
                t=anc[j];tr=[cur,b,t];q.append(RCCXGate(),tr);made.append(tr);cur=t
            q.cz(cur,bits[-1])
            for tr in reversed(made):q.append(RCCXGate().inverse(),tr)
    else:
        q.h(bits[-1]);q.mcx(bits[:-1],bits[-1]);q.h(bits[-1])
    for i,b in enumerate(bits):
        if not (pattern>>i)&1:q.x(b)
    return q
def fused(w,N,relative=False):
    n=6*w+1;q=QuantumCircuit(n);q.x(0);q.x(w);q.x(w-1)
    q.h(range(1,w-1))
    prod=list(range(2*w,4*w));mask=list(range(4*w,6*w));h=6*w
    for i in range(w):q.cx(i,prod[i])
    for j in range(1,w):
        q.cx(prod[j],w+j)
        if (N>>j)&1:q.x(w+j)
        m=2*w-j
        for i in range(w):
            if relative:q.append(RCCXGate(),[i,w+j,mask[i]])
            else:q.ccx(i,w+j,mask[i])
        q.compose(CDKMRippleCarryAdder(m,kind="fixed"),mask[:m]+prod[j:]+[h],inplace=True)
        # The add leaves every mask bit (and its controls) unchanged.
        # Inverse relative phase therefore cancels on all supported terms.
        for i in reversed(range(w)):
            if relative:q.append(RCCXGate().inverse(),[i,w+j,mask[i]])
            else:q.ccx(i,w+j,mask[i])
    return q

ARMS=("original_full","original_matched","cabr","cabr_relative","cabr_gsc")
def components(w,N,arm):
    n=6*w+1;cached=arm.startswith("cabr");chain=arm=="cabr_gsc"
    A=fused(w,N,relative=arm in ("cabr_relative","cabr_gsc")) if cached else old_prep(w,N,True,n)
    scratch=list(range(4*w,6*w))
    bits=list(range(n)) if arm=="original_full" else list(range(1,w-1))
    Z=mark(n,bits,0,scratch,chain)
    def O(e):
        return mark(n,list(range(3*w,3*w+e)),N>>w,scratch,chain) if cached else old_phase(w,N,e,n)
    return A,Z,O
def assemble(w,N,arm,s):
    A,Z,O=components(w,N,arm)
    for e,r in s:
        prev=A.copy()
        for _ in range(r):
            A.compose(O(e),inplace=True);A.compose(prev.inverse(),inplace=True);A.compose(Z,inplace=True);A.compose(prev,inplace=True)
    return A
def domain(w,N):
    p=np.arange((1<<(w-1))+1,1<<w,2,dtype=np.int64)
    inv=p.copy()
    for _ in range(5):inv=(inv*(2-p*inv))&((1<<w)-1)
    q=(N*inv)&((1<<w)-1);res=(p*q-N)//(1<<w)
    assert np.all((p*q-N)%(1<<w)==0)
    assert np.count_nonzero(res==0)==2
    counts=np.array([np.count_nonzero((res&((1<<k)-1))==0) for k in range(w+1)])
    return p,q,res,np.sqrt(np.r_[counts[:-1]-counts[1:],counts[-1]]/len(p))
def evolve(a,s):
    a=np.array(a,dtype=float,copy=True)
    for e,r in s:
        prev=a.copy()
        for _ in range(r):
            a[...,e:]*=-1
            a=2*prev*np.sum(prev*a,axis=-1,keepdims=True)-a
    return a
def exact_probs(w,N,s):
    p,q,r,_=domain(w,N);a=np.ones(len(p))/np.sqrt(len(p))
    for e,n in s:
        prev=a.copy()
        for _ in range(n):
            a*=np.where((r&((1<<e)-1))==0,-1,1)
            a=2*prev*np.dot(prev,a)-a
    out=np.zeros(1<<(2*w));out[p|(q<<w)]=a*a
    return out
def recurrence(pc,zc,oc,s):
    c=pc
    for e,r in s:c=(2*r+1)*c+r*(oc[e]+zc)
    return c
def grover(pc,zc,oc,w,target):
    theta=np.arcsin(np.sqrt(2/(1<<(w-2))))
    k=np.arange(max(1,round(np.pi/(4*theta)-.5))+1)
    p=np.sin((2*k+1)*theta)**2;c=pc+k*(oc+2*pc+zc)
    i=int(np.argmin(c/np.maximum(p,1e-15)));eligible=np.where(p>=target)[0]
    g=int(eligible[0]) if len(eligible) else None
    return dict(expected=int(c[i])/float(p[i]),rounds=int(k[i]),success=float(p[i]),cx=int(c[i]),target_cx=None if g is None else int(c[g]),target_success=None if g is None else float(p[g]),target_rounds=g)
def prime(n):
    return n>=2 and all(n%d for d in range(3,math.isqrt(n)+1,2))
def sample(w):
    rng=random.Random(73893+w);pool=[p for p in range((1<<(w-1))+1,1<<w,2) if prime(p)] if w<=10 else []
    while len(pool)<64:
        p=rng.randrange((1<<(w-1))+1,1<<w,2)
        if p not in pool and prime(p):pool.append(p)
        # 8-bit prime pool smaller than 64; its full pool suffices.
        if w<=10:break
    rng.shuffle(pool);mid=len(pool)//2
    def group(xs,n):
        seen=set()
        while len(seen)<n:seen.add(math.prod(rng.sample(xs,2)))
        nums=sorted(seen);return nums,np.array([domain(w,N)[3] for N in nums])
    return group(pool[:mid],8),group(pool[mid:],24)
def schedules(w):
    s={((w,1),),((w,2),),((w,3),)}
    if w==8:s.add(((4,1),(8,1)))
    rng=random.Random(773+w)
    for e in range(1,w):
        for r in range(1,5):
            for t in range(1,6):s.add(((e,r),(w,t)))
    for _ in range(2200):
        s0=[];e=0
        while e<w:
            e=min(w,e+rng.randint(2,max(3,w//2)));s0.append((e,rng.randint(1,4)))
        s.add(tuple(s0))
    return sorted(s)
def coherent_small():
    from qiskit_aer import AerSimulator
    sim=AerSimulator(method="matrix_product_state",matrix_product_state_truncation_threshold=0)
    for w,N in ((4,143),(5,899)):
        A=fused(w,N,False);B=fused(w,N,True);q=B.compose(A.inverse())
        for i in range(q.num_qubits):q.save_probabilities([i],label=str(i))
        d=sim.run(transpile(q,sim,optimization_level=0)).result();assert d.success
        err=max(float(d.data(0)[str(i)][1]) for i in range(q.num_qubits));assert err<1e-8
        emit(kind="phase_equivalence",width=w,N=N,max_inverse_error=err)
        s=((w//2,1),(w,1));expected=exact_probs(w,N,s)
        for arm in ARMS:
            q=assemble(w,N,arm,s);q.save_probabilities(range(2*w),label="p")
            d=sim.run(transpile(q,sim,optimization_level=0)).result();assert d.success
            p=np.array(d.data(0)["p"]);err=float(np.max(abs(p-expected)))
            assert err<1e-8,(arm,w,err)
            emit(kind="coherent_marginal",width=w,N=N,arm=arm,max_error=err)
def baseline():
    w=8;N=40301;s=((4,1),(8,1));_,_,_,a=domain(w,N)
    probability=float(evolve(a,s)[-1]**2);assert abs(probability-.9849109221249819)<1e-10
    for arm in ARMS:
        A,Z,O=components(w,N,arm);pc=count(A)["cx"];zc=count(Z)["cx"];oc={e:count(O(e))["cx"] for e in (4,8)}
        c=recurrence(pc,zc,oc,s);g=grover(pc,zc,oc[8],w,.98)
        emit(kind="pinned_40301",arm=arm,success=probability,cx=c,expected_cx=c/probability,grover=g,prep_cx=pc,reflection_cx=zc,oracle_cx=oc,pinned_previous_cx=41413,source_sha256=hashlib.sha256(raw.encode()).hexdigest(),scope="component counts; exact conditioned domain")
        for topology in (False,True):
            # Route complete circuits, not sums of component routes. Both
            # arms share the same topology, resources, optimization level.
            qc=assemble(w,N,arm,s)
            gr=assemble(w,N,arm,((w,g["rounds"]),))
            t=count(qc,topology,3);u=count(gr,topology,3)
            emit(kind="complete_circuit",arm=arm,topology="linear_proxy" if topology else "all_to_all",cci=t,grover=u,success=probability,grover_success=g["success"],cci_expected=t["cx"]/probability,grover_expected=u["cx"]/g["success"])
def frontier(w):
    (train_ns,tr),(held_ns,te)=sample(w);ss=schedules(w)
    # Select schedule on training only. Exact integer-round Grover is
    # permitted to choose any round count through its first maximum.
    for arm in ("original_matched","cabr","cabr_relative","cabr_gsc"):
        if w>10 and arm=="original_matched":continue # exponential ANF baseline
        N=train_ns[0];start=time.monotonic();A,Z,O=components(w,N,arm)
        pc=count(A)["cx"];zc=count(Z)["cx"];oc={e:count(O(e))["cx"] for e in range(1,w+1)}
        ranked=[]
        for s in ss:
            p=evolve(tr,s)[...,-1]**2
            c=recurrence(pc,zc,oc,s)
            ranked.append((s,c,float(p.mean()),float(p.min())))
        for target in (.90,.98,.99):
            elig=[x for x in ranked if x[2]>=target]
            if not elig:emit(kind="heldout",arm=arm,width=w,target=target,status="NO_TRAINING_CANDIDATE");continue
            s,c,mean,mi=min(elig,key=lambda x:(x[1]/x[2],-x[3],x[0]))
            p=evolve(te,s)[...,-1]**2;g=grover(pc,zc,oc[w],w,target)
            # Also reprice held-out circuits for three independently selected
            # N values; constants may change compiler cancellations.
            repriced=[]
            for N2 in held_ns[:3]:
                A2,Z2,O2=components(w,N2,arm);pc2=count(A2)["cx"];zc2=count(Z2)["cx"]
                oc2={e:count(O2(e))["cx"] for e in set([w]+[e for e,r in s])}
                repriced.append(dict(N=N2,cci=recurrence(pc2,zc2,oc2,s),grover=grover(pc2,zc2,oc2[w],w,target)))
            emit(kind="heldout",arm=arm,width=w,target=target,schedule=s,training_mean=mean,heldout_mean=float(p.mean()),heldout_min=float(p.min()),heldout_count=len(p),cci_cx=c,cci_expected=float(np.mean(c/np.maximum(p,1e-15))),grover=g,repriced=repriced,prep_cx=pc,reflection_cx=zc,oracle_cx=oc,wall_seconds=time.monotonic()-start,source_N=N,scope="grouped analytic simulation and component cost; not native hardware")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--mode",choices=["validate","pinned","frontier"],required=True);p.add_argument("--width",type=int);a=p.parse_args()
    if a.mode=="validate":coherent_small()
    elif a.mode=="pinned":baseline()
    else:frontier(a.width)
