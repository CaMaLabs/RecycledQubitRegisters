"""Affine carry coordinate transport: keep conditioned rank state in a
prefix-dependent reversible frame, reflect on compact free coordinates,
then transition directly to the next frame. Shared seeded-Grover control.
Exact global reflections and invariant-only block reflections compared.
Bounded classical support enumeration and logical simulation only.
"""
import argparse,math,json,time,functools
import numpy as np
from qiskit import QuantumCircuit
from qiskit.circuit.library import DiagonalGate, UCRYGate, StatePreparation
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
    words=np.arange(M);r=w-2
    masks={i:np.array([bool(B[i].evaluate(x)) for x in range(M)]) for i in range(w+1)}
    vals={i:masks[i].astype(float)/math.sqrt(cnt[i]) for i in masks}
    @functools.lru_cache(None)
    def frame(i):
        # Reversible affine coordinate map, derived only from the accepted
        # prefix support. Gaussian elimination uses column CNOT operations.
        if i==0:return QuantumCircuit(2*w+2),words.copy(),r
        support=words[masks[i]]
        anchor=int(support[0]);q=QuantumCircuit(2*w+2)
        mp=words.copy()^anchor;rows=[int(x)^anchor for x in support]
        for b in range(r):
            if anchor>>b&1:q.x(b+1)
        d=0
        while d<r:
            piv=next((x for x in rows if x>>d),None)
            if piv is None:break
            b=next(j for j in range(d,r) if piv>>j&1)
            if b!=d:
                q.swap(b+1,d+1)
                def sw(x):return x^((((x>>b)^(x>>d))&1)*((1<<b)|(1<<d)))
                rows=[sw(x) for x in rows];mp=sw(mp);piv=sw(piv)
            for j in range(d+1,r):
                if (piv>>j)&1:
                    q.cx(d+1,j+1)
                    def cx(x):return x^(((x>>d)&1)<<j)
                    rows=[cx(x) for x in rows];mp=cx(mp);piv=cx(piv)
            rows=[x^piv if (x>>d)&1 else x for x in rows]
            d+=1
        assert len(set(mp.tolist()))==M and np.max(mp[support])<1<<d
        # Verify the full reversible map using the classical action of
        # each X/CNOT/SWAP gate, separately from elimination code.
        verify=words.copy()
        for ins in q.data:
            ids=[q.find_bit(b).index-1 for b in ins.qubits]
            if ins.operation.name=="x":verify^=1<<ids[0]
            elif ins.operation.name=="cx":verify^=((verify>>ids[0])&1)<<ids[1]
            elif ins.operation.name=="swap":verify^=(((verify>>ids[0])^(verify>>ids[1]))&1)*((1<<ids[0])|(1<<ids[1]))
            else:raise AssertionError(ins.operation.name)
        assert np.array_equal(mp,verify)
        return q,mp,d
    @functools.lru_cache(None)
    def basis(i,encoded):
        if not encoded:
            return QuantumCircuit(2*w+2),words.copy(),r
        return frame(i)
    @functools.lru_cache(None)
    def prep(i,encoded):
        E,mp,d=basis(i,encoded)
        if i==0:return pad(h.init(w),w)
        vec=np.zeros(1<<d);vec[mp[masks[i]]]=1/math.sqrt(cnt[i])
        f=h.anf((vec>0).astype(int).tolist(),d)
        D=c.Diagram(f,d);arms=[]
        for method in ("mux","mobius","isometry"):
            z=c.weighted_prep(d+2,D,1/math.sqrt(cnt[i]),0.,method)
            c.verify_prep(z,vec,d+2);arms.append((method,pad(z,w)))
        return choose(w,arms)
    @functools.lru_cache(None)
    def mixer(i,angle,encoded,block):
        E,mp,d=basis(i,encoded)
        P=prep(i,encoded);z=P.inverse()
        if block:
            # Identity on high encoded coordinates: preserves all affine
            # blocks, but differs from global rank-one reflection off-block.
            f=h.anf([int((x&((1<<d)-1))==0) for x in range(M)],r)
        else:f=zero
        z.compose(phase(f,angle),inplace=True);z.compose(P,inplace=True)
        return z
    def evalpoly(poly):
        out=np.zeros(M,dtype=bool)
        for m in poly:out^=(words&m)==m
        return out
    @functools.lru_cache(None)
    def oracle_options(i,end,encoded):
        E,mp,d=basis(i,encoded);support=mp[masks[i]].tolist()
        target=np.zeros(M,dtype=bool);target[mp[masks[end]]]=True
        options={h.anf(target.astype(int).tolist(),r)}
        # Active-only extension and minimum-degree GF(2) synthesis on
        # the valid support; no assumptions on other affine blocks.
        if encoded:
            active=np.zeros(1<<d,dtype=int);active[mp[masks[end]]]=1
            options.add(h.anf(active.tolist(),d))
        else:
            options.add(suffix(acc,w,N,i,end))
        degree_limit=d if encoded else r
        columns={m:sum(int((x&m)==m)<<j for j,x in enumerate(support)) for m in range(1<<degree_limit)}
        goal=sum(int(target[x])<<j for j,x in enumerate(support))
        for order in (sorted(columns,key=lambda m:(m.bit_count(),m)),sorted(columns,key=lambda m:(m.bit_count(),-m)),sorted(columns,key=lambda m:(m.bit_count(),-columns[m].bit_count(),m))):
            b={}
            for m in order:
                v=columns[m];coef=1<<m
                while v and v.bit_length()-1 in b:
                    a,z=b[v.bit_length()-1];v^=a;coef^=z
                if v:b[v.bit_length()-1]=(v,coef)
            v=goal;coef=0
            while v:
                a,z=b[v.bit_length()-1];v^=a;coef^=z
            options.add(frozenset(m for m in columns if coef>>m&1))
        for poly in options:assert np.array_equal(evalpoly(poly)[support],target[support])
        return tuple(sorted(options,key=lambda x:(len(x),tuple(sorted(x)))))
    @functools.lru_cache(None)
    def oracle(i,end,angle,encoded):
        options=[]
        for poly in oracle_options(i,end,encoded):
            q=phase(poly,angle);cost=e.count(q,level=3)
            options.append((cost["cx"],cost["depth"],tuple(sorted(poly)),poly,q))
        _,_,_,poly,q=min(options,key=lambda x:x[:3]);return poly,q
    def run(seq,initial,encoded,block):
        prev=initial;E,mp,d=basis(prev,encoded)
        q=prep(prev,encoded).copy();trace=[];stages=[]
        for end in seq:
            rounds=phase_schedule(cnt[end]/cnt[prev]);stats=[]
            for gamma,phi in rounds:
                poly,O=oracle(prev,end,gamma,encoded)
                R=mixer(prev,phi,encoded,block)
                q.compose(O,inplace=True);q.compose(R,inplace=True)
                prediction=evalpoly(poly)[mp]
                trace.append((prev,end,gamma,phi,prediction,mp,d,block))
                stats.append(dict(oracle=e.count(O,level=3),mixer=e.count(R,level=3)))
            # Verify at each boundary by temporarily decoding, NOT
            # inserted into the measured circuit. Ideal support exact.
            chk=q.compose(E.inverse());v=verify_uniform(chk,B[end],w)
            nxtE,nxtmp,nxtd=basis(end,encoded) if end!=w else (QuantumCircuit(2*w+2),words.copy(),r)
            # Coherent frame transport, not a new state initialization.
            T=E.inverse();T.compose(nxtE,inplace=True);q.compose(T,inplace=True)
            stages.append(dict(previous=prev,end=end,active_rank=d,rounds=len(rounds),transition=e.count(T,level=3),components=stats,**v))
            prev=end;E,mp,d=nxtE,nxtmp,nxtd
        q.compose(pad(h.readout(w,qq),w),inplace=True)
        st,peak,_=sparse(q);hit=0.
        for z,a in st.items():
            assert z>>(2*w)==0
            x=z&((1<<w)-1);y=(z>>w)&((1<<w)-1)
            if x*y==N and x>1 and y>1:hit+=abs(a)**2
        assert abs(hit-1)<1e-8
        return q,trace,dict(success=float(hit),oracle_uses=len(trace),stages=stages,peak=peak)
    def stress(trace,p,initial):
        # Model X/Z errors on the original rank coordinates. Coordinate
        # transform itself has no gate-noise model; all arms see identical
        # logical channel per round. Block reflections are modeled exactly.
        rho=np.outer(vals[initial],vals[initial]).astype(complex)
        perms=[words^(1<<b) for b in range(r)];signs=[1-2*((words>>b)&1) for b in range(r)]
        def noise(a):
            if not p:return a
            m=sum(a[np.ix_(perm,perm)] for perm in perms)+sum(a*sg[:,None]*sg[None,:] for sg in signs)
            return (1-p)*a+p*m/(2*r)
        rho=noise(rho)
        for prev,end,gamma,phi,f,mp,d,block in trace:
            rho=noise(rho)
            ph=np.exp(1j*gamma*f);rho*=ph[:,None]*ph.conj()[None,:]
            a=np.exp(1j*phi)-1;v=vals[prev]
            # Each affine block gets a copy of the conditioned uniform
            # state; for global mixer, only the original accepted state.
            vectors=[v]
            if block and d<r:
                inv=np.argsort(mp);base=mp[masks[prev]]
                for label in range(1,1<<(r-d)):
                    z=np.zeros(M);z[inv[base|(label<<d)]]=1/math.sqrt(cnt[prev]);vectors.append(z)
            V=np.stack(vectors,axis=1)
            # Orthogonal block projectors. Apply I+a VV^T from both sides.
            rho=rho+a*V@(V.T@rho)
            rho=rho+a.conjugate()*(rho@V)@V.T
            rho=noise(rho)
        assert abs(np.trace(rho)-1)<1e-8
        return float(np.real(np.diag(rho)[masks[w]].sum()))
    schedules={899:(2,5),1591:(2,3,6),2491:(2,3,6),40301:(3,8),
               46127:(3,8),250997:(4,9),1022117:(3,6,10)}
    seq=schedules[N];feasible=[i for i in seq[:-1] if 2<cnt[i]<M]
    arms=[("ordinary_grover",(w,),0,False,False),("cci_pinned",seq,0,False,False),
          ("cci_transport_exact",seq,0,True,False),("cci_transport_block",seq,0,True,True)]
    for i in feasible:
        for encoded,block in ((False,False),(True,False),(True,True)):
            arms.append(("seeded_"+str(i)+("_block" if block else "_transport" if encoded else "_pinned"),(w,),i,encoded,block))
    for name,s,initial,enc,block in arms:
        t=time.monotonic();q,trace,meta=run(s,initial,enc,block)
        cost=e.count(q,level=3);lin=e.count(q,topology=True,level=3)
        assert abs(stress(trace,0,initial)-meta["success"])<1e-8
        noise=[dict(p=p,success=stress(trace,p,initial)) for p in (.002,.02,.1)]
        emit(kind="transport_arm",N=N,width=w,mode=name,schedule=s,initial_prefix=initial,
             encoded=enc,block=block,compiled=cost,linear=lin,noise=noise,
             simulator_only=True,wall_seconds=time.monotonic()-t,**meta)
    emit(kind="summary",N=N,width=w,counts=cnt,wall_seconds=time.monotonic()-start,
         affine_dimensions={i:frame(i)[2] for i in set(seq)|{0}},classical_synthesis_seconds=classical)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--width",type=int,required=True);p.add_argument("--N",type=int,required=True);a=p.parse_args();audit(a.width,a.N)
