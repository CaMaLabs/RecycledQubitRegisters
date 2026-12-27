"""Active carry checkpoint recovery, bounded logical simulation.

Syndrome-conditioned bit flips and failure-triggered reset/reprepare are CPTP
channels, never postselected. They are not full quantum error correction.
Compare direct prefix preparation + exact Grover, exact uniform Grover, and
CCI with and without checkpoints; report dynamic branch resource estimates.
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
    @functools.lru_cache(None)
    def checkpoint(end):
        valid=masks[end];invalid=~valid
        # Choose one bit that maps the most rejected one-bit neighbors
        # into the accepted prefix. No final factor predicate is consulted.
        scores=[int(np.count_nonzero(invalid & valid[words^(1<<b)])) for b in range(w-2)]
        b=max(range(w-2),key=lambda b:(scores[b],-b))
        eligible=invalid & valid[words^(1<<b)]
        pred=h.anf(eligible.astype(int).tolist(),w-2)
        assert not np.any(evaluate(pred)&valid)
        assert np.all(valid[(words[eligible]^(1<<b))])
        # A measured Boolean flag is reset, not coherently uncomputed.
        # Report cost of syndrome compute plus separate dynamic primitives.
        fc=e.count(compute(w,pred,2*w),level=3)
        fl=e.count(compute(w,pred,2*w),topology=True,level=3)
        sc=e.count(compute(w,prefix[end],2*w),level=3)
        sl=e.count(compute(w,prefix[end],2*w),topology=True,level=3)
        pc=e.count(prep(end),level=3);pl=e.count(prep(end),topology=True,level=3)
        return b,eligible,dict(prefix=end,bit=b,rejected_words=int(invalid.sum()),
            corrected_words=scores[b],flag=fc,flag_linear=fl,syndrome=sc,syndrome_linear=sl,
            reprepare=pc,reprepare_linear=pl)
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
            if policy!="none" and index and prev!=trace[index-1][0]:
                # A skipped zero-round stage has identical prefix support.
                rho=channel(rho,check_error)
                b,eligible,meta=checkpoint(prev);valid=masks[prev]
                before=float(np.real(np.diag(rho)[~valid].sum()))
                trigger=0.
                if policy=="flip":
                    # Syndrome projection and conditional bit flip;
                    # no discarded shots, preserves accepted branch.
                    hit=eligible[:,None]*eligible[None,:]*rho
                    miss=(~eligible)[:,None]*(~eligible)[None,:]*rho
                    trigger=float(np.real(np.trace(hit)))
                    perm=perms[b]
                    rho=miss+hit[np.ix_(perm,perm)]
                elif policy=="reset":
                    # Failure branch resets register and prepares earlier
                    # prefix, not the final factor state. All shots retained.
                    trigger=before
                    rho=valid[:,None]*valid[None,:]*rho+trigger*np.outer(vals[prev],vals[prev])
                else:raise ValueError(policy)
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
          ("cci_flip_checkpoint",seq,0,"sparse","flip"),
          ("cci_reset_checkpoint",seq,0,"sparse","reset")]
    for i in feasible:arms.append(("prefix_seeded_grover_"+str(i),(w,),i,"sparse","none"))
    cache={}
    for name,s,initial,mode,policy in arms:
        t=time.monotonic();key=(s,initial,mode)
        if key not in cache:
            q,trace,meta=run(s,mode,initial);cost=e.count(q,level=3);lin=e.count(q,topology=True,level=3)
            cache[key]=(q,trace,meta,cost,lin)
        q,trace,meta,cost,lin=cache[key]
        boundaries=[prev for j,(prev,end,*_) in enumerate(trace) if j and prev!=trace[j-1][0]] if policy!="none" else []
        details=[checkpoint(i)[2] for i in boundaries]
        extra=0;extra_lin=0;branch_extra=0;branch_extra_lin=0
        for d in details:
            if policy=="flip":extra+=d["flag"]["cx"];extra_lin+=d["flag_linear"]["cx"]
            else:
                extra+=d["syndrome"]["cx"];extra_lin+=d["syndrome_linear"]["cx"]
                branch_extra+=d["reprepare"]["cx"];branch_extra_lin+=d["reprepare_linear"]["cx"]
        # Cost is a component sum, not a native dynamic-circuit transpilation.
        noise=[]
        for k in ("X","Z","XZ"):
            for p in (.002,.02,.1):
                for overhead in (0.,p*.25,p) if details else (0.,):
                    r=stress(trace,p,k,initial,policy,overhead)
                    exp_branch=sum(ev["trigger"]*d["reprepare"]["cx"] for ev,d in zip(r["events"],details)) if policy=="reset" else 0.
                    noise.append(dict(channel=k,p=p,checkpoint_error=overhead,
                                      expected_cx=cost["cx"]+extra+exp_branch,**r))
        stress0=stress(trace,0,"XZ",initial,policy)
        assert abs(stress0["success"]-meta["success"])<1e-8
        assert all(ev["trigger"]<1e-10 for ev in stress0["events"])
        emit(kind="reconditioning_arm",N=N,width=w,mode=name,schedule=s,initial_prefix=initial,
             compiled=cost,linear=lin,checkpoints=details,checkpoint_policy=policy,
             dynamic_cost=dict(cx_fixed=cost["cx"]+extra,cx_worst=cost["cx"]+extra+branch_extra,
                  linear_fixed=lin["cx"]+extra_lin,linear_worst=lin["cx"]+extra_lin+branch_extra_lin,
                  syndrome_measurements=len(details),syndrome_resets=len(details),conditional_rank_resets_worst=(w-2)*len(details) if policy=="reset" else 0),
             noise=noise,logical_only=True,wall_seconds=time.monotonic()-t,**meta)
    emit(kind="summary",N=N,width=w,wall_seconds=time.monotonic()-start,counts=cnt,simulator_only=True,
         classical_synthesis_seconds=classical)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--width",type=int,required=True);p.add_argument("--N",type=int,required=True);a=p.parse_args();audit(a.width,a.N)
