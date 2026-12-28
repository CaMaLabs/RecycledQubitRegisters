"""Fused known-bit quotient carry lift, used identically by CCI and Grover.
A[j] xor q[j]=N[j] after quotient-bit extraction.  The outgoing carry
into the upper accumulator is q[j] if N[j]=0, otherwise zero.
Use it directly as the carry-in for the truncated ripple, instead of
recomputing the resolved bit and its carry. Fixed factor endpoints are
specialized in both algorithms. No factor-dependent synthesis.
"""
import argparse,math,random,time
import numpy as np
from qiskit import QuantumCircuit
import qrr_cci_lookup_free_carry_lift as lift
import qrr_cci_wave_mixer as wave
from qrr_cci_sparse_verify import sparse
from qrr_cci_wave_resonance import uniform_reflection
from qrr_cci_persistent_carry_cache import partial_strip,verify_basis,emit
from qrr_cci_cheap_syndrome_reinforcement import cost,fresh
from qrr_cci_secondary_phase_lock import batch,build,new_cohort
from qrr_cci_distributed_carry_syndromes import new_test
from qrr_cci_adaptive_carry_resonance import heldout
from qrr_cci_wave_subharmonic import TRAIN,HOLDOUT,GRID,model,spectral,prime,new_cases
from qrr_cci_wave_phase_locked import new_holdout as dev_cases
from qrr_cci_wave_recursive_resonance import new_holdout as old_holdout

def maj(z,a,b,c):
    z.cx(a,b);z.cx(a,c);z.ccx(c,b,a)
def uma(z,a,b,c):
    z.ccx(c,b,a);z.cx(a,c);z.cx(c,b)
def add_carry(z,src,dst,cin):
    # The source and input carry are restored; overflow is discarded.
    m=len(dst)
    if not m:return
    for i in range(m-1):maj(z,src[i],dst[i],cin if i==0 else src[i-1])
    z.cx(src[-1],dst[-1]);z.cx(cin if m==1 else src[-2],dst[-1])
    for i in reversed(range(m-1)):uma(z,src[i],dst[i],cin if i==0 else src[i-1])

def fused(w,N,end):
    p,q,a,scratch,helper,n=lift.registers(w,end);z=QuantumCircuit(n);z.x(q[0])
    for i in range(w):
        if i in (0,w-1):z.x(a[i])
        else:z.cx(p[i],a[i])
    adds=[]
    for j in range(1,w):
        z.cx(a[j],q[j])
        if N>>j&1:z.x(q[j])
        t=QuantumCircuit(n);t.cx(q[j],a[j]);m=len(a)-j-1
        for i in range(min(w-1,m)):
            if i+1==w-1:t.cx(q[j],scratch[i])
            else:t.ccx(q[j],p[i+1],scratch[i])
        add_carry(t,scratch[:m],a[j+1:],helper if N>>j&1 else q[j])
        for i in reversed(range(min(w-1,m))):
            if i+1==w-1:t.cx(q[j],scratch[i])
            else:t.ccx(q[j],p[i+1],scratch[i])
        z.compose(t,inplace=True);adds.append(t)
    return z,adds,(p,q,a,scratch,helper,n)

def phase(w,N,end,angles):
    U,_,regs=fused(w,N,end);z=U.copy();a=regs[2]
    for j,g in enumerate(angles,w):
        if N>>j&1:z.x(a[j])
        z.p(-float(g),a[j])
        if N>>j&1:z.x(a[j])
    z.compose(U.inverse(),inplace=True);return z

def readout(w,N):
    U,_,regs=fused(w,N,0)
    for j in range(w):
        if N>>j&1:U.x(regs[2][j])
    return U

def oracle(w,N):
    U,_,regs=fused(w,N,w);p,q,a,scratch,helper,n=regs;z=U.copy();b=a[w:]
    neg=[a[j] for j in range(w,2*w) if not(N>>j&1)]
    if neg:z.x(neg)
    z.ccx(b[0],b[1],scratch[0])
    for j in range(2,w):z.ccx(scratch[j-2],b[j],scratch[j-1])
    z.p(math.pi,scratch[w-2])
    for j in reversed(range(2,w)):z.ccx(scratch[j-2],b[j],scratch[j-1])
    z.ccx(b[0],b[1],scratch[0])
    if neg:z.x(neg)
    z.compose(U.inverse(),inplace=True);return z

def verify(w,N,ends):
    rng=random.Random(9103+w);base=(1<<(w-1))+1
    vals=[base+2*x for x in range(1<<(w-2))] if w<=8 else [base,(1<<w)-1]+[base+2*rng.randrange(1<<(w-2)) for _ in range(12)]
    for end in ends:
        U,adds,regs=fused(w,N,end);op=lift.bitops(U)
        for p in vals:
            q=N*pow(p,-1,1<<w)%(1<<w);v,f=lift.eval_ops(op,p)
            assert v==p|(q<<w)|(((p*q)%(1<<(w+end)))<<(2*w)) and abs(f)<1e-9,(w,end,p,v)
        if end==w:
            for b in (1,w//2,w-2):
                # Existing persistent-cache primitive on the new arithmetic.
                strip=partial_strip(w,N,(b,),U,adds,regs)
                verify_basis(w,N,U,strip,(b,),vals,regs)
    rd=lift.bitops(readout(w,N));oo=lift.bitops(oracle(w,N))
    for p in vals:
        q=N*pow(p,-1,1<<w)%(1<<w);v,_=lift.eval_ops(rd,p);assert v==p|(q<<w)
        v,a=lift.eval_ops(oo,p);assert v==p and abs(a-(math.pi if p*q==N else 0.))<1e-8
    if w<=6:
        def superposition(Q):
            z=QuantumCircuit(Q.num_qubits);z.x([0,w-1]);z.h(range(1,w-1));z.compose(Q,inplace=True);return sparse(z)[0]
        angles=[.13+.03*j for j in range(w)]
        a=superposition(phase(w,N,w,angles));b=superposition(wave.phase_stream(w,N,w,angles))
        err=max(abs(a.get(i,0)-b.get(i,0)) for i in set(a)|set(b));assert err<1e-8
        emit(kind="amplitude_validation",width=w,N=N,error=err,workspace_clean=True)
    emit(kind="basis_validation",width=w,N=str(N),inputs=len(vals),ends=ends,oracle_verified=True,cache_compatible=True)

def resource(w,N,large=False):
    ends=sorted(set((0,1,w//2,w))) if large else list(range(w+1))
    new={};old={}
    for k in ends:
        a=lift.counts(fused(w,N,k)[0]);b=lift.counts(lift.lift(w,N,k)[0]);new[k]=a["cx_6_per_toffoli"];old[k]=b["cx_6_per_toffoli"]
        emit(kind="lift_cost",width=w,N=str(N),end=k,fused=a,legacy=b,reduction=1-new[k]/old[k])
    read=lift.counts(readout(w,N))["cx_6_per_toffoli"];oc=lift.counts(oracle(w,N))["cx_6_per_toffoli"]
    oldoc=lift.counts(lift.phase_oracle(w,N,w))["cx_6_per_toffoli"]
    U,adds,regs=fused(w,N,w);oldU,oldadds,oldregs=lift.lift(w,N,w)
    for b in (1,w//2,w-2):
        nc=2*lift.counts(partial_strip(w,N,(b,),U,adds,regs))["cx_6_per_toffoli"]
        oc2=2*lift.counts(partial_strip(w,N,(b,),oldU,oldadds,oldregs))["cx_6_per_toffoli"]
        emit(kind="cache_update",width=w,N=str(N),bit=b,fused=nc,legacy=oc2)
    verify(w,N,[0,1,w//2,w])
    emit(kind="resource_summary",width=w,N=str(N),fused_full=2*new[w],legacy_full=2*old[w],fused_low=2*new[0],legacy_low=2*old[0],
         fused_read=read,legacy_clean_read=old[0],fused_oracle=oc,legacy_oracle=oldoc)
    if large:return
    r=w-2;rounds=max(1,math.ceil(math.pi/(4*math.asin(math.sqrt(2/(1<<r))))-.5-1e-12))
    reflect=lift.counts(uniform_reflection(w,.37))["cx_6_per_toffoli"]
    c=cost(w,N);c2=dict(c);c2.update(low=new[0],read=read,ripple={k:2*v for k,v in new.items() if k},grover=rounds*(oc+reflect)+read)
    return c,c2

PIN={8:(12,8.,("warm_locked","all",1.,.375,math.pi,"add")),
     9:(24,12.,("warm_locked","all",1.,.375,math.pi,"add")),
     10:(24,12.,("warm_locked","all",1.,.375,math.pi,"add")),
     11:(24,12.,("locked","early",.5,.75,math.pi,"add")),
     12:(24,12.,("locked","early",.5,.75,math.pi,"add")),
     13:(24,12.,("signed","early",.5,.1875,1.5*math.pi,"add")),
     14:(24,12.,("locked","early",.5,.75,math.pi,"add"))}
def holdout(w):
    a,b=new_cohort(w);c,d=fresh(w);e,f=new_test(w)
    used={n for _,n in TRAIN+HOLDOUT+new_cases()+old_holdout()+dev_cases()}|set(heldout(w))|set(a)|set(b)|set(c)|set(d)|set(e)|set(f)
    ps=[p for p in range((1<<(w-1))+1,1<<w,2) if prime(p)]
    rng=random.Random(20270303+w);out=[]
    while len(out)<3:
        p,q=rng.sample(ps,2);n=p*q
        if n not in used:used.add(n);out.append(n)
    return out

def main(w,N,large):
    begin=time.monotonic()
    if large or w<=6:resource(w,N,True);return
    hold=holdout(w);omega=np.median([spectral(ww,nn,2,model(ww,nn,2))[1] for ww,nn in TRAIN],axis=0)
    for N in hold:
        old,new=resource(w,N);data=build(w,N);L,T,cfg=PIN[w]
        for name,config in (("phase_locked",cfg),("matched_full",("full","all",0.,0.,0.,"add"))):
            a=batch(w,L,T,omega,[config],data,old)[0];b=batch(w,L,T,omega,[config],data,new)[0]
            assert abs(a["success"]-b["success"])<1e-12
            emit(kind="holdout",width=w,N=N,mode=name,L=L,T=T,config=config,legacy=a,fused=b)
    emit(kind="summary",width=w,elapsed=time.monotonic()-begin,holdout_count=len(hold),simulation_only=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--width",type=int,required=True);p.add_argument("--N",type=int,default=899);p.add_argument("--resource-only",action="store_true");a=p.parse_args();main(a.width,a.N,a.resource_only)
