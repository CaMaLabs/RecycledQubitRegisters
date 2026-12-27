"""CCI-Wave: phase-streamed arithmetic plus local coherent mixers.
Toy exact state evolution and independently synthesized circuit primitives.
Phase penalties are public carry mismatches, never a factor lookup oracle.
No per-instance angle optimization or adaptive reading of the answer.
Hard-guard mixers move only pairs satisfying the previous carry prefix.
No measurement, reset, or postselection. Logical resource sums only.
"""
import math,argparse,time,json,itertools,functools
import numpy as np
from qiskit import QuantumCircuit
from qiskit.circuit.library import RXGate
import qrr_cci_lookup_free_carry_lift as lift
from qrr_cci_sparse_verify import sparse

def emit(**x):print(json.dumps(x,default=str),flush=True)
def phase_stream(w,N,active,angles):
    # Compute carries once, apply all active carry mismatch phases, uncompute.
    U,_,(p,q,a,scratch,helper,n)=lift.lift(w,N,active);z=U.copy()
    assert len(angles)==active
    for j,ang in enumerate(angles,w):
        b=a[j]
        if N>>j&1:z.x(b)
        z.p(-ang,b)
        if N>>j&1:z.x(b)
    z.compose(U.inverse(),inplace=True)
    return z
def syndrome(w,N,k,target):
    U,_,(p,q,a,scratch,helper,n)=lift.lift(w,N,k)
    z=QuantumCircuit(n+2);z.compose(U,range(n),inplace=True)
    bits=a[w:w+k];neg=[b for j,b in enumerate(bits,w) if not N>>j&1]
    if neg:z.x(neg)
    if len(bits)==1:z.cx(bits[0],target)
    elif len(bits)==2:z.ccx(*bits,target)
    else:
        z.ccx(bits[0],bits[1],scratch[0])
        for j in range(2,len(bits)):z.ccx(scratch[j-2],bits[j],scratch[j-1])
        z.cx(scratch[len(bits)-2],target)
        for j in reversed(range(2,len(bits))):z.ccx(scratch[j-2],bits[j],scratch[j-1])
        z.ccx(bits[0],bits[1],scratch[0])
    if neg:z.x(neg)
    z.compose(U.inverse(),range(n),inplace=True)
    return z
def mixer(w,N,k,mask,beta):
    ids=[j+1 for j in range(w-2) if mask>>j&1];pivot=ids[0]
    if k==0:
        z=QuantumCircuit(w)
        for j in ids[1:]:z.cx(pivot,j)
        z.rx(-2*beta,pivot)
        for j in reversed(ids[1:]):z.cx(pivot,j)
        return z
    *_,n=lift.registers(w,k)
    g1=syndrome(w,N,k,n);g2=syndrome(w,N,k,n+1)
    z=g1.copy();z.x(ids);z.compose(g2,inplace=True);z.x(ids)
    for j in ids[1:]:z.cx(pivot,j)
    z.append(RXGate(-2*beta).control(2),[n,n+1,pivot])
    for j in reversed(ids[1:]):z.cx(pivot,j)
    # Pair guard remains invariant across the rotation: when both flags
    # are 1 endpoints interchange, otherwise no amplitude moves.
    z.x(ids);z.compose(g2.inverse(),inplace=True);z.x(ids);z.compose(g1.inverse(),inplace=True)
    return z
def diag(N,w,x):
    p=(1<<(w-1))+1+2*x;q=N*pow(p,-1,1<<w)%(1<<w)
    return [(int((p*q)^N)>>(w+j))&1 for j in range(w)]
def audit(w,N):
    t=time.monotonic();r=w-2;M=1<<r;words=np.arange(M)
    # Enumeration only in classical simulator, not in circuit construction.
    mismatch=np.array([diag(N,w,int(x)) for x in words])
    valid={k:np.all(mismatch[:,:k]==0,axis=1) for k in range(w+1)}
    target=valid[w];assert target.sum()==2
    @functools.lru_cache(None)
    def phase_count(k):
        q=phase_stream(w,N,k,[.193+.011*j for j in range(k)])
        cost=lift.counts(q)
        if w<=8:
            ops=lift.bitops(q)
            for x in words:
                p=(1<<(w-1))+1+2*int(x)
                result,ang=lift.eval_ops(ops,p)
                assert result==p and abs(ang+np.dot(mismatch[x,:k], [.193+.011*j for j in range(k)]))<1e-8
        return cost
    @functools.lru_cache(None)
    def mixer_count(k,weight):
        # Unrouted gate counts are position-independent for equal-weight
        # masks; representative component depth is only a proxy.
        q=mixer(w,N,k,(1<<weight)-1,.217)
        return lift.counts(q)
    def verify_mixer_primitives():
        # Explicit quantum amplitude checks on one-, two-, and three-bit
        # masks at each available toy prefix, including blocked transitions.
        if w>6:return 0
        count=0
        for k in (0,1,w//2):
            for size in range(1,min(3,r)+1):
                mask=(1<<size)-1;U=mixer(w,N,k,mask,.217)
                for x in words:
                    p=(1<<(w-1))+1+2*int(x);y=int(x)^mask
                    q=QuantumCircuit(U.num_qubits);q.x([j for j in range(w) if p>>j&1]);q.compose(U,inplace=True)
                    st,_,_=sparse(q)
                    ep=(1<<(w-1))+1+2*y
                    if valid[k][x] and valid[k][y]:
                        exp={p:math.cos(.217),ep:1j*math.sin(.217)}
                    else:exp={p:1.}
                    assert max(abs(st.get(z,0)-exp.get(z,0)) for z in set(st)|set(exp))<1e-8,(w,k,mask,x,st)
                    count+=1
        return count
    verified=verify_mixer_primitives();emit(kind="primitive_validation",N=N,width=w,verified_quantum_inputs=verified)
    def driver_masks(radius):
        # All low-weight translations, defined independently of target.
        return tuple(sum(1<<j for j in c) for size in range(1,radius+1) for c in itertools.combinations(range(r),size))
    def connected(k,masks):
        left=set(map(int,words[valid[k]]));sizes=[]
        while left:
            v=left.pop();todo=[v];n=1
            while todo:
                v=todo.pop()
                for m in masks:
                    u=v^m
                    if u in left:left.remove(u);todo.append(u);n+=1
            sizes.append(n)
        return sorted(sizes,reverse=True)
    for k in sorted(set([w//3,w//2,2*w//3])):
        emit(kind="connectivity",N=N,width=w,prefix=k,states=int(valid[k].sum()),
             components={radius:connected(k,driver_masks(radius)) for radius in (1,2,3)})
    def run(mode,radius,layers,total):
        # Fixed linear Trotter annealing, all angles depend on layer index
        # and width only. No target-specific optimization or early stopping.
        a=np.ones(M,dtype=complex)/math.sqrt(M);masks=driver_masks(radius);dt=total/layers
        sum_cx=sum_ccx=sum_depth=0;maxq=w;checkpoints=[]
        for j in range(layers):
            t=(j+.5)/layers;s=t
            active=w if mode=="flat" else min(w,max(1,math.ceil(t*w)))
            # Reuse one arithmetic computation for all currently active phases.
            weights=np.ones(active)
            gamma=dt*s
            a*=np.exp(-1j*gamma*(mismatch[:,:active]@weights))
            cost=phase_count(active);sum_cx+=cost["cx"];sum_ccx+=cost["ccx"];sum_depth+=cost["depth"];maxq=max(maxq,cost["qubits"])
            guard=max(0,active-1) if mode=="guarded" else 0
            beta=dt*(1-s)*r/len(masks)
            for mask in masks:
                perm=words^mask
                eligible=valid[guard]&valid[guard][perm]
                out=np.cos(beta)*a+1j*np.sin(beta)*a[perm]
                a=np.where(eligible,out,a)
                cost=mixer_count(guard,mask.bit_count());sum_cx+=cost["cx"];sum_ccx+=cost["ccx"];sum_depth+=cost["depth"];maxq=max(maxq,cost["qubits"])
            assert abs(np.vdot(a,a).real-1)<1e-8
            if j==layers-1 or (j+1)%max(1,layers//4)==0:
                checkpoints.append(dict(layer=j+1,active=active,prefix_probability=float(np.sum(abs(a[valid[active]])**2))))
        hit=float(np.sum(abs(a[target])**2));read=lift.counts(lift.clean_readout(w,N))
        proxy=sum_cx+6*sum_ccx+read["cx_6_per_toffoli"]
        return dict(success=hit,oracle_passes=layers,cx=sum_cx,ccx=sum_ccx,cx_proxy=proxy,component_depth=sum_depth+read["depth"],qubits=max(maxq,read["qubits"]),checkpoints=checkpoints)
    # Same parameter grid for all instances and methods. Report every row.
    # Guarded multi-bit mixing is costly: use radius 2/3 on the small cases,
    # uniform fixed angles; all data retained even when recovery is poor.
    for mode,radius in (("flat",1),("flat",2),("wave",1),("wave",2),("wave",3),("guarded",1),("guarded",2),("guarded",3)):
        for layers,total in ((8,4.),(16,8.),(32,16.)):
            row=run(mode,radius,layers,total)
            emit(kind="wave_result",N=N,width=w,mode=mode,radius=radius,layers=layers,total_time=total,simulator_only=True,**row)
    emit(kind="summary",N=N,width=w,seconds=time.monotonic()-t,phase_cache_entries=phase_count.cache_info().currsize,mixer_cache_entries=mixer_count.cache_info().currsize)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--width",type=int,required=True);p.add_argument("--N",type=int,required=True);a=p.parse_args();audit(a.width,a.N)
