"""Persistent reversible carry cache.
Keep p, q=N/p mod 2^w, and p*q live across phase operations. For a local
factor-bit mixer erase only the affected quotient suffix, remove changed
p-bit contributions from the retained partial product, rotate, and restore.
Also test independent p/q product-cache updates (no quotient invariant),
whose update gate count is linear for a fixed-size bit window.
No tables enter circuit synthesis. Component costs and toy exact simulation.
"""
import argparse,math,itertools,functools,time,json,random
import numpy as np
from qiskit import QuantumCircuit
from qiskit.circuit.library import CDKMRippleCarryAdder
import qrr_cci_lookup_free_carry_lift as lift
import qrr_cci_wave_mixer as wave
from qrr_cci_sparse_verify import sparse
from qrr_cci_wave_subharmonic import TRAIN,GRID,model,spectral,resources
from qrr_cci_wave_phase_locked import new_holdout
def emit(**x):print(json.dumps(x,default=str),flush=True)
def controlled_source_add(w,control,source,shift,a,scratch,helper):
    m=len(a)-shift;z=QuantumCircuit(helper+1)
    for k,bit in enumerate(source[:m]):z.ccx(control,bit,scratch[k])
    z.append(CDKMRippleCarryAdder(m,kind="fixed"),scratch[:m]+a[shift:]+[helper])
    for k,bit in reversed(list(enumerate(source[:m]))):z.ccx(control,bit,scratch[k])
    return z
def partial_strip(w,N,bits,U,adds,regs):
    p,q,a,scratch,helper,n=regs;first=min(bits);z=QuantumCircuit(n)
    # Earlier quotient bits are invariant under changes at/above first.
    for k in reversed(range(first,w)):
        z.compose(adds[k-1].inverse(),inplace=True)
        if N>>k&1:z.x(q[k])
        z.cx(a[k],q[k])
    # Remove only changed p-bit contributions to retained product.
    for b in bits:
        z.compose(controlled_source_add(w,p[b],q[:first],b,a,scratch,helper).inverse(),inplace=True)
    return z
def independent_strip(w,bits,side,regs):
    p,q,a,scratch,helper,n=regs;z=QuantumCircuit(n)
    control,source=(p,q) if side=="p" else (q,p)
    for b in bits:z.compose(controlled_source_add(w,control[b],source,b,a,scratch,helper).inverse(),inplace=True)
    return z
def drive(w,N,bits,beta,n):
    z=QuantumCircuit(n);r=len(bits)
    for k in (1,2):
        for subset in itertools.combinations(bits,k):
            mask=sum(1<<(b-1) for b in subset)
            q=wave.mixer(w,N,0,mask,beta)
            z.compose(q,range(w),inplace=True)
    return z
def cleanup(w,adds,regs):
    p,q,a,scratch,helper,n=regs;z=QuantumCircuit(n)
    for add in reversed(adds):z.compose(add.inverse(),inplace=True)
    for j in reversed(range(w)):z.cx(p[j],a[j])
    return z
def direct_phase(w,N,angles,regs):
    p,q,a,scratch,helper,n=regs;z=QuantumCircuit(n)
    for j,v in enumerate(angles,w):
        if N>>j&1:z.x(a[j])
        z.p(-float(v),a[j])
        if N>>j&1:z.x(a[j])
    return z
def verify_basis(w,N,U,strip,bits,vals,regs):
    p,q,a,scratch,helper,n=regs;M=1<<w
    u=lift.bitops(U);s=lift.bitops(strip);inv=lift.bitops(strip.inverse());mask=sum(1<<b for b in bits);j=min(bits)
    for x in vals:
        y=N*pow(x,-1,M)%M;z,f=lift.eval_ops(u,x)
        out,f=lift.eval_ops(s,z);low=y% (1<<j)
        want=x|(low<<w)|(((x&~mask)*low)<<(2*w))
        assert out==want and abs(f)<1e-9,(w,bits,x,out,want)
        other=x^mask;y2=N*pow(other,-1,M)%M
        zz,f=lift.eval_ops(inv,out^mask)
        assert zz==other|(y2<<w)|((other*y2)<<(2*w)) and abs(f)<1e-9
    return len(vals)
def verify_independent(w,N,U,strip,bits,side,vals):
    u=lift.bitops(U);s=lift.bitops(strip);inv=lift.bitops(strip.inverse());mask=sum(1<<b for b in bits)
    for x in vals:
        y=N*pow(x,-1,1<<w)%(1<<w);z,_=lift.eval_ops(u,x);out,_=lift.eval_ops(s,z)
        reduced=(x&~mask)*y if side=="p" else x*(y&~mask)
        assert out==x|(y<<w)|(reduced<<(2*w))
        xx,yy=(x^mask,y) if side=="p" else (x,y^mask)
        zz,f=lift.eval_ops(inv,out^(mask if side=="p" else mask<<w))
        assert zz==xx|(yy<<w)|((xx*yy)<<(2*w)) and abs(f)<1e-9
    return len(vals)
def exact_superposition(w,N,U,strip,bits,regs):
    if w>6:return None
    n=U.num_qubits;angles=[.13+.03*j for j in range(w)]
    A=QuantumCircuit(n);A.x([0,w-1]);A.h(range(1,w-1))
    B=A.copy();A.compose(U,inplace=True);A.compose(direct_phase(w,N,angles,regs),inplace=True)
    A.compose(strip,inplace=True);A.compose(drive(w,N,bits,.217,n),inplace=True);A.compose(strip.inverse(),inplace=True)
    A.compose(U.inverse(),inplace=True)
    B.compose(wave.phase_stream(w,N,w,angles),inplace=True);B.compose(drive(w,N,bits,.217,n),inplace=True)
    a,_,_=sparse(A);b,_,_=sparse(B)
    err=max(abs(a.get(z,0)-b.get(z,0)) for z in set(a)|set(b));assert err<1e-8
    return err
def windows(w,size,reverse=False):
    r=w-2
    if size>=r:return [tuple(range(1,w-1))]
    starts=list(range(1,r-size+2,max(1,size-1)))
    if starts[-1]!=r-size+1:starts.append(r-size+1)
    z=[tuple(range(s,s+size)) for s in starts]
    return z[::-1] if reverse else z
def audit(w,N,simulate):
    begin=time.monotonic();r=w-2;U,adds,regs=lift.lift(w,N,w);n=U.num_qubits
    rng=random.Random(711+w);vals=list(range(1,1<<w,2)) if w<=6 else [1,(1<<w)-1]+[rng.randrange(1,1<<w,2) for _ in range(6)]
    uc=lift.counts(U);cl=lift.counts(cleanup(w,adds,regs));rc=lift.counts(lift.clean_readout(w,N))
    phase=lift.counts(wave.phase_stream(w,N,w,[.21]*w))["cx_6_per_toffoli"]
    emit(kind="base",N=N,width=w,U=uc,cleanup=cl,rebuild_phase_cx=phase,readout=rc)
    @functools.lru_cache(None)
    def strip_cost(bits):
        z=partial_strip(w,N,bits,U,adds,regs)
        c=lift.counts(z);v=verify_basis(w,N,U,z,bits,vals,regs)
        eq=exact_superposition(w,N,U,z,bits,regs)
        emit(kind="partial_cache",N=N,width=w,bits=bits,retained_quotient_bits=min(bits),
             strip=c,verified_basis_inputs=v,quantum_amplitude_error=eq,
             update_cx=2*c["cx_6_per_toffoli"],full_rebuild_cx=2*uc["cx_6_per_toffoli"])
        return c["cx_6_per_toffoli"]
    # Independent factor-cache moves are a separate primitive, not
    # equivalent to quotient-conditioned search. They expand the domain.
    for b in (1,w//2,w-2):
        bits=(b,)
        strip_cost(bits)
        for side in ("p","q"):
            z=independent_strip(w,bits,side,regs);c=lift.counts(z)
            v=verify_independent(w,N,U,z,bits,side,vals)
            emit(kind="independent_cache",N=N,width=w,bits=bits,side=side,
                verified_basis_inputs=v,update_cx=2*c["cx_6_per_toffoli"],resources=c,
                quotient_condition_not_preserved=True)
    if not simulate:
        emit(kind="summary",N=N,width=w,elapsed=time.monotonic()-begin,resource_only=True);return
    omega=np.median([spectral(ww,nn,2,model(ww,nn,2))[1] for ww,nn in TRAIN],axis=0)
    M=1<<r;xs=np.arange(M);err=np.array([wave.diag(N,w,int(x)) for x in xs]);target=(err.sum(axis=1)==0);assert target.sum()==2
    g=resources(w,N)[2]
    # Preserve the proven phase-linked pulse; vary only the mixer window.
    for L,T,phi,delta in ((12,8.,0.,math.pi),(24,12.,1.5*math.pi,math.pi/2)):
        t=(np.arange(L)+.5)/L;dt=T/L;theta=np.cumsum(np.interp(t,GRID,omega)*dt)-.5*np.interp(t,GRID,omega)*dt
        q=.375*theta+phi;base=dt*(1-t);beta=base*(1+.25*(np.cos(q)+np.cos(2*q+delta)));beta*=base.sum()/beta.sum()
        gam=dt*t;j=np.arange(w)[None,:];center=t[:,None]*(w-1)
        env=.35+.65*np.exp(-.5*((j-center)/max(1,w/4))**2)
        G=gam[:,None]*(1-.25*env*np.sin(q[:,None]+math.pi*j/max(1,w-1)));G*=gam.sum()/G.sum(axis=0)
        for size,reverse in ((r,False),(2,False),(3,False),(4,False),(3,True),(4,True)):
            ws=windows(w,min(size,r),reverse);a=np.ones(M,complex)/math.sqrt(M);live=uc["cx_6_per_toffoli"]+cl["cx_6_per_toffoli"];rebuild=rc["cx_6_per_toffoli"]
            for step in range(L):
                a*=np.exp(-1j*(err@G[step]));bits=ws[step%len(ws)]
                masks=[sum(1<<(b-1) for b in sub) for k in (1,2) for sub in itertools.combinations(bits,k)]
                b=beta[step]*r/len(masks)
                for mask in masks:a=np.cos(b)*a+1j*np.sin(b)*a[xs^mask]
                mixer_cx=len(bits)*(len(bits)-1)
                # Live phase gates do not require arithmetic recomputation.
                live+=2*strip_cost(bits)+mixer_cx
                rebuild+=phase+mixer_cx
            p=float(np.sum(abs(a[target])**2));assert abs(np.vdot(a,a).real-1)<1e-8
            emit(kind="cache_wave",N=N,width=w,passes=L,total_time=T,window_size=size,reverse=reverse,windows=ws,
                success=p,live_cx_proxy=live,rebuild_cx_proxy=rebuild,grover_proxy=g,
                live_expected=live/max(p,1e-12),rebuild_expected=rebuild/max(p,1e-12),
                independent_cache_not_used=True)
    emit(kind="summary",N=N,width=w,elapsed=time.monotonic()-begin,simulation_only=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--width",type=int,required=True);p.add_argument("--N",type=int,required=True);p.add_argument("--resource-only",action="store_true");a=p.parse_args();audit(a.width,a.N,not a.resource_only)
