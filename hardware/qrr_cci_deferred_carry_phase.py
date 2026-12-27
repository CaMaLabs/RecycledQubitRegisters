"""Deferred high carries through an implicit partial-product tableau.

Low quotient arithmetic remains reversible. High product bits are never
ripple-propagated: either kick phase directly from weighted p_i q_j cells,
or resolve only a chosen high-bit prefix into a Fourier accumulator.
All Fourier work is uncomputed. No factor lookup, measurement or reset.
"""
import argparse, math, random, time
import numpy as np
from qiskit import QuantumCircuit
from qiskit.circuit.library import QFTGate
import qrr_cci_lookup_free_carry_lift as lift
import qrr_cci_wave_mixer as wave
from qrr_cci_sparse_verify import sparse
from qrr_cci_persistent_carry_cache import emit
from qrr_cci_wave_subharmonic import TRAIN,GRID,model,spectral,resources,fwht,spectrum_driver
from qrr_cci_adaptive_carry_resonance import pulse,heldout
from qrr_cci_wave_phase_locked import new_holdout as dev_cases

TAU=2*math.pi
def bits(x,n):return [j for j in range(n) if x>>j&1]
def low_lift(w,N):
    U,_,regs=lift.lift(w,N,0)
    # Low product is exactly N mod 2^w on every odd-p branch.
    # It can be cleaned by known X gates, leaving q entangled with p.
    read=U.copy()
    for j in bits(N,w):read.x(regs[2][j])
    return U,read,regs

def direct(w,N,theta,regs):
    p,q,a,scratch,helper,n=regs;z=QuantumCircuit(n)
    for i in range(w):
        for j in range(w):
            ang=math.remainder(theta*(1<<(i+j)),TAU)
            if abs(ang)>1e-12:z.cp(ang,p[i],q[j])
    z.global_phase=-math.remainder(theta*N,TAU)
    return z

def dyadic(w,N,k,regs):
    # Exact angular mod reduction before any floating point conversion.
    p,q,a,scratch,helper,n=regs;z=QuantumCircuit(n);d=1<<(w+k)
    for i in range(w):
        for j in range(w):
            num=(1<<(i+j))%d
            if num:z.cp(TAU*num/d,p[i],q[j])
    z.global_phase=-TAU*(N%d)/d
    return z

def fourier(w,N,k,regs):
    # Output equals floor(p*q/2^w) mod 2^k because p*q low
    # bits already equal N. Each partial-product cell is temporary,
    # never carried to the next column.
    p,q,a,scratch,helper,n=regs;f=list(range(n,n+k));z=QuantumCircuit(n+k)
    z.h(f);d=1<<(w+k);low=N% (1<<w)
    for l in range(k):
        num=(-low*(1<<l))%d
        if num:z.p(TAU*num/d,f[l])
    for i in range(w):
        for j in range(w):
            active=[(l,(1<<(i+j+l))%d) for l in range(k)]
            active=[(l,num) for l,num in active if num]
            if not active:continue
            z.ccx(p[i],q[j],helper)
            for l,num in active:z.cp(TAU*num/d,helper,f[l])
            z.ccx(p[i],q[j],helper)
    z.append(QFTGate(k).inverse(),f)
    return z

def fourier_penalty(w,N,k,angles,regs):
    F=fourier(w,N,k,regs);z=F.copy();n=regs[-1]
    for j,g in enumerate(angles):
        if N>>(w+j)&1:z.x(n+j)
        z.p(-float(g),n+j)
        if N>>(w+j)&1:z.x(n+j)
    z.compose(F.inverse(),inplace=True)
    return z

def verify(w,N,U,read,regs):
    u=lift.bitops(read);r=w-2
    for x in range(1<<r):
        p=(1<<(w-1))+1+2*x;q=N*pow(p,-1,1<<w)%(1<<w)
        out,f=lift.eval_ops(u,p)
        assert out==p|(q<<w) and abs(f)<1e-9
    n=regs[-1];k=min(w,4);theta=TAU/(1<<(w+k));D=dyadic(w,N,k,regs);F=fourier(w,N,k,regs)
    A=QuantumCircuit(n+k);A.x([0,w-1]);A.h(range(1,w-1));A.compose(U,range(n),inplace=True)
    base=A.copy();A.compose(F,inplace=True);st,_,_=sparse(A)
    expected={}
    for x in range(1<<r):
        p=(1<<(w-1))+1+2*x;q=N*pow(p,-1,1<<w)%(1<<w);a=N% (1<<w)
        z=p|(q<<w)|(a<<(2*w))|(((p*q)>>w)% (1<<k)<<n)
        expected[z]=1/math.sqrt(1<<r)
    err=max(abs(st.get(z,0)-expected.get(z,0)) for z in set(st)|set(expected));assert err<1e-8,(w,err)
    # Exact diagonal matched with bit-resolved arithmetic, workspace reset.
    angles=[.11+.07*j for j in range(k)]
    B=base.copy();B.compose(fourier_penalty(w,N,k,angles,regs),inplace=True);B.compose(U.inverse(),range(n),inplace=True)
    C=QuantumCircuit(max(B.num_qubits,wave.phase_stream(w,N,k,angles).num_qubits))
    C.x([0,w-1]);C.h(range(1,w-1));Q=wave.phase_stream(w,N,k,angles);C.compose(Q,range(Q.num_qubits),inplace=True)
    b,_,_=sparse(B);c,_,_=sparse(C)
    eq=max(abs(b.get(z,0)-c.get(z,0)) for z in set(b)|set(c));assert eq<1e-8,(w,eq)
    B=base.copy();B.compose(D,range(n),inplace=True);B.compose(U.inverse(),range(n),inplace=True)
    st,_,_=sparse(B);de=0.
    for x in range(1<<r):
        p=(1<<(w-1))+1+2*x;q=N*pow(p,-1,1<<w)%(1<<w)
        want=np.exp(1j*theta*(p*q-N))/math.sqrt(1<<r)
        de=max(de,abs(st.get(p,0)-want))
    assert len(st)==1<<r and de<1e-8
    emit(kind="exact_validation",width=w,N=N,inputs=1<<r,fourier_amplitude_error=err,
         penalty_amplitude_error=eq,dyadic_amplitude_error=de,all_work_clean=True)

def cost(w,N,large=False):
    U,read,regs=low_lift(w,N);u=lift.counts(U);rd=lift.counts(read);n=regs[-1]
    ks=sorted(set([1,min(4,w),min(8,w)]+([] if large else list(range(1,w+1)))))
    f={};d={};r={}
    direct_generic=lift.counts(direct(w,N,.371/(1<<(2*w)),regs))
    for k in ks:
        d[k]=lift.counts(dyadic(w,N,k,regs));f[k]=lift.counts(fourier_penalty(w,N,k,[.19]*k,regs))
        r[k]=lift.counts(wave.phase_stream(w,N,k,[.19]*k))
    emit(kind="resources",width=w,N=str(N),low_quotient=u,clean_readout=rd,
         direct_generic=direct_generic,dyadic=d,fourier_penalty=f,ripple=r)
    if w<=6:verify(w,N,U,read,regs)
    return dict(u=u["cx_6_per_toffoli"],read=rd["cx_6_per_toffoli"],direct=direct_generic["cx_6_per_toffoli"],
                d={k:v["cx_6_per_toffoli"] for k,v in d.items()},f={k:v["cx_6_per_toffoli"] for k,v in f.items()},
                r={k:v["cx_6_per_toffoli"] for k,v in r.items()},
                original_read=lift.counts(lift.clean_readout(w,N))["cx_6_per_toffoli"])

def model_data(w,N):
    x=np.arange(1<<(w-2));ps=(1<<(w-1))+1+2*x
    delta=np.array([int(p)*(N*pow(int(p),-1,1<<w)%(1<<w))-N for p in ps],dtype=np.int64)
    assert np.all(delta%(1<<w)==0)
    target=delta==0;assert target.sum()==2
    err=np.array([wave.diag(N,w,int(i)) for i in x])
    return delta//(1<<w),target,err,spectrum_driver(w-2)

def cfgs():
    # Fixed candidates; learn only the schedule, never a solution.
    yield ("full",1,0)
    for shape in (1,2,3):yield ("prefix",shape,0)
    for scale in (.5,1,2,4,8,16):
        for sign in (-1,1):yield ("linear",scale,sign)
    for shape in (1,2,3):
        for sign in (-1,1):yield ("dyadic",shape,sign)

def active(w,j,L,shape):
    t=(j+.5)/L
    if shape==1:return max(1,min(w,math.ceil(t*w)))
    if shape==2:return max(1,min(w,math.ceil(math.sqrt(t)*w)))
    return max(1,min(w,math.ceil((.5+.5*t)*w)))

def evaluate(w,L,T,omega,cfg,m,c):
    delta,target,err,driver=m;mode,v,sgn=cfg
    beta,G=pulse(w,L,T,omega);a=np.ones(len(delta),complex)/math.sqrt(len(delta));rc=0;fc=0;ac=0;ks=[]
    for j in range(L):
        k=w if mode=="full" else active(w,j,L,v) if mode in ("prefix","dyadic") else w
        ks.append(k)
        if mode in ("full","prefix"):
            a*=np.exp(-1j*(err[:,:k]@G[j,:k]))
            rc+=c["r"][k];fc+=2*c["u"]+c["f"][k]
        elif mode=="dyadic":
            # Integer dyadic kicks: exact modular phase, no high carries.
            a*=np.exp(1j*sgn*TAU*(delta%(1<<k))/(1<<k))
            ac+=2*c["u"]+c["d"][k]
        else:
            # Continuous linear phase; no modular truncation is assumed.
            a*=np.exp(1j*sgn*TAU*v*G[j].mean()*delta/(1<<w))
            ac+=2*c["u"]+c["direct"]
        a=fwht(fwht(a[None,:])*np.exp(-1j*beta[j]*driver)[None,:])[0]
    p=float(np.sum(abs(a[target])**2));assert abs(np.vdot(a,a).real-1)<1e-8
    mix=L*(w-2)*(w-3)
    if mode in ("full","prefix"):
        rc+=mix+c["original_read"];fc+=mix+c["read"]
        best=min(fc,rc)
    else:
        ac+=mix+c["read"];best=ac
    return dict(success=p,ripple_cx=rc or None,fourier_cx=fc or None,direct_cx=ac or None,
                expected=best/max(p,1e-12),expected_fourier=fc/max(p,1e-12) if fc else None,
                expected_ripple=rc/max(p,1e-12) if rc else None,active=ks)

def main(w,N,large):
    begin=time.monotonic()
    if large:
        cost(w,N,True);return
    if w<=6:
        cost(w,N);return
    omega=np.median([spectral(ww,nn,2,model(ww,nn,2))[1] for ww,nn in TRAIN],axis=0)
    dev=[n for ww,n in dev_cases() if ww==w];hold=heldout(w)
    # Heldouts used by adaptive carry experiment are excluded as well.
    rng=random.Random(20270119+w);from qrr_cci_wave_subharmonic import prime
    ps=[p for p in range((1<<(w-1))+1,1<<w,2) if prime(p)]
    used=set(dev)|set(hold)
    from qrr_cci_wave_subharmonic import HOLDOUT,new_cases
    from qrr_cci_wave_recursive_resonance import new_holdout as old_holdout
    used|={n for _,n in TRAIN+HOLDOUT+new_cases()+old_holdout()+dev_cases()}
    hold=[]
    while len(hold)<3:
        p,q=rng.sample(ps,2);n=p*q
        if n not in used:used.add(n);hold.append(n)
    configs=list(cfgs());budget=[(12,8.),(24,12.),(32,16.)];scores={}
    # Gate counts are independent of N except single-qubit X, ignored here.
    c=cost(w,dev[0]);_,_,g=resources(w,dev[0])
    for N in dev:
        m=model_data(w,N)
        for L,T in budget:
            for cfg in configs:
                z=evaluate(w,L,T,omega,cfg,m,c)
                scores.setdefault((L,T,cfg),[]).append(z["expected"]/g)
    selected={mode:min((k for k in scores if k[2][0]==mode),key=lambda k:np.mean(scores[k])) for mode in ("full","prefix","linear","dyadic")}
    emit(kind="frozen",width=w,dev=dev,holdout=hold,selected=selected,
        dev_expected_ratios={k:float(np.mean(scores[v])) for k,v in selected.items()})
    for N in hold:
        m=model_data(w,N)
        c=cost(w,N);_,_,g=resources(w,N)
        emit(kind="aliases",width=w,N=N,counts={k:int(np.sum(m[0]%(1<<k)==0)) for k in range(1,w+1)})
        for mode,(L,T,cfg) in selected.items():
            z=evaluate(w,L,T,omega,cfg,m,c);emit(kind="holdout",width=w,N=N,mode=mode,L=L,T=T,config=cfg,grover=g,**z)
    emit(kind="summary",width=w,elapsed=time.monotonic()-begin,simulation_only=True,holdout_count=len(hold))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--width",type=int,required=True);p.add_argument("--N",type=int,default=899);p.add_argument("--resource-only",action="store_true");a=p.parse_args();main(a.width,a.N,a.resource_only)
