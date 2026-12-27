"""Compressed carry checkpoint membership: reuse the existing prefix BDD,
rather than recompute every product carry. Exact BDD, minterm, ANF, and
multiplexed detectors are verified coherently over every rank word.
Partial carry/parity detectors are allowed false negatives, never false
positives on the accepted prefix. Dynamic component cost, logical noise
only, not a native hardware evaluation or proof of scalable factoring.
"""
import argparse,math,json,time,functools
import numpy as np
from qiskit import QuantumCircuit
from qiskit.circuit.library import DiagonalGate, UCRYGate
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
    def restricted_polys(prev,end,protection):
        # The previous exact prefix is an invariant. Outside that support
        # the next Boolean phase function is unconstrained ("don't care").
        # Select inexpensive ANF representations by GF(2) elimination on
        # symbolic carry constraints restricted to the feasible subspace.
        valid=[x for x in range(M) if B[prev].evaluate(x)]
        # Prioritize bits that most often cross the accepted-prefix boundary.
        bits=sorted(range(w-2),key=lambda b:(-sum(not B[prev].evaluate(x^(1<<b)) for x in valid),b))
        if protection=="halo_all":chosen=bits
        elif protection=="halo_half":chosen=bits[:max(1,(len(bits)+1)//2)]
        elif protection=="halo_one":chosen=bits[:1]
        elif protection=="sparse":chosen=[]
        else:raise ValueError(protection)
        support=sorted(set(valid)|{x^(1<<b) for x in valid for b in chosen})
        goal=sum(int(B[end].evaluate(x))<<j for j,x in enumerate(support))
        cols={m:sum(int((x&m)==m)<<j for j,x in enumerate(support)) for m in range(M)}
        variants={prefix[end]}
        suff=suffix(acc,w,N,prev,end)
        if all((sum((x&m)==m for m in suff)%2)==int(B[end].evaluate(x)) for x in support):variants.add(suff)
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
    def select_phase(prev,end,gamma,mode):
        polys=(prefix[end],) if mode=="full" else restricted_polys(prev,end,mode)
        candidates=[]
        for p in polys:
            q=phase(p,gamma);co=e.count(q,level=3)
            candidates.append((co["cx"],co["depth"],tuple(sorted(p)),p,q))
        _,_,_,poly,q=min(candidates,key=lambda x:x[:3])
        return poly,q
    masks={i:np.array([bool(B[i].evaluate(x)) for x in range(M)]) for i in range(w+1)}
    vals={i:masks[i].astype(float)/math.sqrt(cnt[i]) for i in range(w+1)}
    words=np.arange(M)
    def evaluate(poly):
        ans=np.zeros(M,dtype=bool)
        for m in poly:ans^=(words&m)==m
        return ans
    def run(seq,mode,initial=0):
        q=prep(initial).copy();prev=initial;trace=[];stage_info=[]
        for end in seq:
            valid=masks[prev];target=masks[end]
            err_neighbors=np.concatenate([words[valid]^(1<<b) for b in range(w-2)])
            angles=phase_schedule(cnt[end]/cnt[prev])
            checks=[]
            for gamma,phi in angles:
                poly,P=select_phase(prev,end,gamma,mode)
                q.compose(P,inplace=True);q.compose(mixer(prev,phi),inplace=True)
                prediction=evaluate(poly);alias=prediction!=target
                assert not np.any(alias&valid)
                halo_error=float(np.mean(alias[err_neighbors]))
                if mode=="halo_all":assert halo_error==0
                trace.append((prev,end,gamma,phi,prediction))
                checks.append(dict(terms=len(poly),neighbor_alias=halo_error,
                                   global_alias=float(np.mean(alias)),phase_cx=e.count(P,level=3)["cx"]))
            ver=verify_uniform(q,B[end],w)
            stage_info.append(dict(previous=prev,end=end,rounds=len(angles),checks=checks,**ver))
            prev=end
        q.compose(pad(h.readout(w,qq),w),inplace=True)
        st,peak,_=sparse(q);hit=0.
        for z,a in st.items():
            assert z>>(2*w)==0
            x=z&((1<<w)-1);y=(z>>w)&((1<<w)-1)
            if x*y==N and x>1 and y>1:hit+=abs(a)**2
        assert abs(hit-1)<1e-8
        return q,trace,dict(success=float(hit),oracle_uses=len(trace),stages=stage_info,peak=peak)
    def cube_detector(cubes,complement=False):
        q=QuantumCircuit(2*w+2);t=2*w
        if complement:q.x(t)
        # BDD root-to-terminal paths are disjoint; XOR works as OR.
        for mask,pattern in cubes:
            ctr=[i+1 for i in range(w-2) if (mask>>i)&1]
            neg=[i+1 for i in range(w-2) if (mask>>i)&1 and not (pattern>>i)&1]
            if neg:q.x(neg)
            if not ctr:q.x(t)
            elif len(ctr)==1:q.cx(ctr[0],t)
            elif len(ctr)==2:q.ccx(*ctr,t)
            else:q.mcx(ctr,t)
            if neg:q.x(neg)
        return q
    def paths(D,node,target,mask=0,pattern=0):
        if node<2:return [(mask,pattern)] if node==target else []
        j,a,b=D.edges[node];bit=1<<j
        return paths(D,a,target,mask|bit,pattern)+paths(D,b,target,mask|bit,pattern|bit)
    def verify_detector(q,mask):
        # The input is uniform over all rank words: this also checks that
        # the detector introduces no unwanted data-dependent phases.
        st,_,_=sparse(prep(0).compose(q))
        want={int(x)<<1 | (int(mask[x])<<(2*w)):1/math.sqrt(M) for x in words}
        overlap=sum(st.get(k,0)*v for k,v in want.items())
        assert abs(abs(overlap)-1)<1e-8
        err=max(abs(st.get(k,0)-overlap/abs(overlap)*want.get(k,0)) for k in set(st)|set(want))
        assert err<1e-8
        return float(err)
    @functools.lru_cache(None)
    def checkpoint(end,policy):
        valid=masks[end];invalid=~valid;D=B[end];t=2*w
        pc=e.count(prep(end),level=3);pl=e.count(prep(end),topology=True,level=3)
        an=compute(w,h.xor(h.ONE,prefix[end]),t)
        variants=[("anf",an,invalid)]
        if policy!="reset":
            for value in (0,1):
                cubes=paths(D,D.root,value)
                variants.append(("bdd_paths_"+str(value),cube_detector(cubes,complement=value==1),invalid))
                cubes=[(M-1,int(x)) for x in words if bool(valid[x])==bool(value)]
                variants.append(("minterms_"+str(value),cube_detector(cubes,complement=value==1),invalid))
            # An exact uniformly controlled Y rotation maps flag |0> to
            # |1> without input-dependent phase for rejection rows.
            q=QuantumCircuit(2*w+2)
            q.append(UCRYGate((np.pi*invalid.astype(float)).tolist()),[t]+list(range(1,w-1)))
            variants.append(("mux",q,invalid))
        if policy=="partial":
            # Cheap detectors: individual carry mismatches, affine rank
            # parities valid for every accepted word, and rejected BDD cubes.
            for j in range(w,w+end):
                poly=h.xor(acc[j],h.ONE) if N>>j&1 else acc[j]
                bad=evaluate(poly)
                if np.any(bad) and not np.any(bad&valid):variants.append(("carry_"+str(j-w),compute(w,poly,t),bad))
            for mask in range(1,M):
                # parity signature of the prior accepted rank set
                parity=np.array([(int(x)&mask).bit_count()%2 for x in words],dtype=bool)
                if np.all(parity[valid]==parity[valid][0]):
                    bad=parity^parity[valid][0]
                    poly=h.anf(bad.astype(int).tolist(),w-2)
                    variants.append(("parity_"+str(mask),compute(w,poly,t),bad))
            for mask,pattern in paths(D,D.root,0):
                bad=(words&mask)==pattern
                variants.append(("rejected_cube_"+str(mask)+"_"+str(pattern),cube_detector([(mask,pattern)]),bad))
        neighbor=np.concatenate([words[valid]^(1<<b) for b in range(w-2)])
        escaped=neighbor[invalid[neighbor]]
        candidates=[]
        for name,q,bad in variants:
            assert not np.any(bad&valid)
            cx=e.count(q,level=3)
            coverage=float(np.mean(bad[escaped])) if len(escaped) else 0.
            candidates.append((name,q,bad,cx,coverage))
        exact=[x for x in candidates if np.array_equal(x[2],invalid)]
        ref=min(exact,key=lambda x:(x[3]["cx"],x[3]["depth"],x[0]))
        if policy=="partial":
            cap=max(4,ref[3]["cx"]//4)
            options=[x for x in candidates if x[3]["cx"]<=cap and x[4]>0]
            chosen=max(options,key=lambda x:(x[4],-x[3]["cx"],-x[3]["depth"],x[0])) if options else ref
        else:chosen=ref
        name,q,bad,sc,coverage=chosen;sl=e.count(q,topology=True,level=3)
        err=verify_detector(q,bad)
        return bad,dict(prefix=end,method=name,rejected_words=int(invalid.sum()),detected_words=int(bad.sum()),
            neighbor_coverage=coverage,exact_detector=bool(np.array_equal(bad,invalid)),verified_amplitude_error=err,
            syndrome=sc,syndrome_linear=sl,reprepare=pc,reprepare_linear=pl,
            candidate_count=len(candidates),exact_options=[dict(method=x[0],cx=x[3]["cx"]) for x in exact])
    def stress(trace,p,kind,initial=0,policy="none",check_error=0.):
        rho=np.outer(vals[initial],vals[initial]).astype(complex)
        perms=[words^(1<<b) for b in range(w-2)]
        signs=[1-2*((words>>b)&1) for b in range(w-2)]
        events=[]
        def channel(r,rate=p):
            if rate==0:return r
            mix=np.zeros_like(r)
            if kind in ("X","XZ"):
                for perm in perms:mix+=r[np.ix_(perm,perm)]
            if kind in ("Z","XZ"):
                for sign in signs:mix+=r*sign[:,None]*sign[None,:]
            return (1-rate)*r+rate*mix/((w-2)*(2 if kind=="XZ" else 1))
        # An initial BDD state preparation is not assumed noise-free:
        # apply the same initial logical preparation channel to all arms.
        rho=channel(rho)
        for index,(prev,end,gamma,phi,f) in enumerate(trace):
            # Prior-stage checkpoint immediately before the first oracle
            # of the next nontrivial stage; no final-answer checkpoint.
            if policy!="none" and ((index and prev!=trace[index-1][0]) or (index==0 and initial>0)):
                # A skipped zero-round stage has identical prefix support.
                rho=channel(rho,check_error)
                detected,meta=checkpoint(prev,policy);valid=masks[prev]
                before=float(np.real(np.diag(rho)[~valid].sum()))
                trigger=float(np.real(np.diag(rho)[detected].sum()))
                # Measure only the chosen syndrome; a failed branch is
                # reconstructed. No final factor predicate or discarded shots.
                keep=~detected
                rho=keep[:,None]*keep[None,:]*rho+trigger*np.outer(vals[prev],vals[prev])
                after=float(np.real(np.diag(rho)[~valid].sum()))
                assert abs(np.trace(rho)-1)<1e-8 and after<=before+1e-10
                events.append(dict(prefix=prev,trigger=trigger,leak_before=before,leak_after=after))
                # Conservative logical overhead sensitivity; not a device model.
                rho=channel(rho,check_error)
            rho=channel(rho)
            ph=np.exp(1j*gamma*f);rho*=ph[:,None]*ph.conj()[None,:]
            v=vals[prev];a=np.exp(1j*phi)-1
            row=v@rho;col=rho@v
            rho=rho+a*np.outer(v,row)+a.conjugate()*np.outer(col,v)+abs(a)**2*(v@col)*np.outer(v,v)
            rho=channel(rho)
        assert abs(np.trace(rho)-1)<1e-8
        return dict(success=float(np.real(np.diag(rho)[masks[w]].sum())),events=events)
    schedules={899:(2,5),1591:(2,3,6),2491:(2,3,6),40301:(3,8),
               46127:(3,8),250997:(4,9),1022117:(3,6,10)}
    seq=schedules[N]
    # Exclude any saturated prefix that already determines final factors.
    # The prefix-seeded control receives the same BDD state preparation
    # and exact phase optimizer. Report its costs, never omit it.
    feasible=[i for i in seq[:-1] if 2<cnt[i]<M]
    arms=[("exact_grover",(w,),0,"full","none"),
          ("cci_sparse",seq,0,"sparse","none"),
          ("cci_reset_checkpoint",seq,0,"sparse","reset"),
          ("cci_compressed_checkpoint",seq,0,"sparse","compressed"),
          ("cci_partial_checkpoint",seq,0,"sparse","partial")]
    for i in feasible:
        arms.append(("prefix_seeded_grover_"+str(i),(w,),i,"sparse","none"))
        arms.append(("prefix_seeded_grover_checkpoint_"+str(i),(w,),i,"sparse","compressed"))
    cache={}
    for name,s,initial,mode,policy in arms:
        t=time.monotonic();key=(s,initial,mode)
        if key not in cache:
            q,trace,meta=run(s,mode,initial);cost=e.count(q,level=3);lin=e.count(q,topology=True,level=3)
            cache[key]=(q,trace,meta,cost,lin)
        q,trace,meta,cost,lin=cache[key]
        boundaries=[prev for j,(prev,end,*_) in enumerate(trace) if (j and prev!=trace[j-1][0]) or (j==0 and initial>0)] if policy!="none" else []
        details=[checkpoint(i,policy)[1] for i in boundaries]
        extra=0;extra_lin=0;branch_extra=0;branch_extra_lin=0
        for d in details:
            extra+=d["syndrome"]["cx"];extra_lin+=d["syndrome_linear"]["cx"]
            branch_extra+=d["reprepare"]["cx"];branch_extra_lin+=d["reprepare_linear"]["cx"]
        # Cost is a component sum, not a native dynamic-circuit transpilation.
        noise=[]
        for k in ("X","Z","XZ"):
            for p in (.002,.02,.1):
                for overhead in (0.,p*.25,p) if details else (0.,):
                    r=stress(trace,p,k,initial,policy,overhead)
                    exp_branch=sum(ev["trigger"]*d["reprepare"]["cx"] for ev,d in zip(r["events"],details)) if policy!="none" else 0.
                    noise.append(dict(channel=k,p=p,checkpoint_error=overhead,
                                      expected_cx=cost["cx"]+extra+exp_branch,**r))
        stress0=stress(trace,0,"XZ",initial,policy)
        assert abs(stress0["success"]-meta["success"])<1e-8
        assert all(ev["trigger"]<1e-10 for ev in stress0["events"])
        emit(kind="compressed_checkpoint_arm",N=N,width=w,mode=name,schedule=s,initial_prefix=initial,
             compiled=cost,linear=lin,checkpoints=details,checkpoint_policy=policy,
             dynamic_cost=dict(cx_fixed=cost["cx"]+extra,cx_worst=cost["cx"]+extra+branch_extra,
                  linear_fixed=lin["cx"]+extra_lin,linear_worst=lin["cx"]+extra_lin+branch_extra_lin,
                  syndrome_measurements=len(details),syndrome_resets=len(details),conditional_rank_resets_worst=(w-2)*len(details) if policy!="none" else 0),
             noise=noise,logical_only=True,wall_seconds=time.monotonic()-t,**meta)
    emit(kind="summary",N=N,width=w,wall_seconds=time.monotonic()-start,counts=cnt,simulator_only=True,
         classical_synthesis_seconds=classical)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--width",type=int,required=True);p.add_argument("--N",type=int,required=True);a=p.parse_args();audit(a.width,a.N)
