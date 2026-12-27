"""Distributed CRT carry syndromes for CCI.
A low quotient lift supplies p*q=N mod 2^w. Independent odd-modulus
syndromes test p*q=N mod m without a high product/carry register.
Small truth tables implement public modular arithmetic, not factor lookup.
All modular work is clean and reused serially; no measurement/postselection.
"""
import argparse,math,random,time,functools
import numpy as np
from qiskit import QuantumCircuit
import qrr_cci_lookup_free_carry_lift as lift
from qrr_cci_deferred_carry_phase import low_lift,model_data
from qrr_cci_adaptive_carry_resonance import pulse,heldout
from qrr_cci_wave_subharmonic import TRAIN,HOLDOUT,GRID,model,spectral,resources,fwht,prime,new_cases
from qrr_cci_wave_phase_locked import new_holdout as dev_cases
from qrr_cci_wave_recursive_resonance import new_holdout as old_holdout
from qrr_cci_sparse_verify import sparse
from qrr_cci_persistent_carry_cache import emit
import qrr_cci_wave_mixer as wave

PRIMES=(3,5,7,11,13,17,19,23,29,31,37,41,43,47,53,59,61,67)
def moduli(w):
    out=[];prod=1
    for m in PRIMES:
        out.append(m);prod*=m
        if prod>=1<<w:break
    assert prod>=1<<w
    return out

def mcx(z,c,t,work):
    if len(c)==0:z.x(t);return
    if len(c)==1:z.cx(c[0],t);return
    if len(c)==2:z.ccx(*c,t);return
    z.ccx(c[0],c[1],work[0])
    for j in range(2,len(c)-1):z.ccx(work[j-2],c[j],work[j-1])
    z.ccx(work[len(c)-3],c[-1],t)
    for j in reversed(range(2,len(c)-1)):z.ccx(work[j-2],c[j],work[j-1])
    z.ccx(c[0],c[1],work[0])

def adjacent(z,word,bit,reg,control,work):
    others=[j for j in range(len(reg)) if j!=bit]
    neg=[reg[j] for j in others if not(word>>j&1)]
    if neg:z.x(neg)
    mcx(z,[control]+[reg[j] for j in others],reg[bit],work)
    if neg:z.x(neg)

def transposition(z,a,b,reg,control,work):
    path=[];x=a
    for j in range(len(reg)):
        if (a^b)>>j&1:path.append((x,j));x^=1<<j
    for word,j in path:adjacent(z,word,j,reg,control,work)
    for word,j in reversed(path[:-1]):adjacent(z,word,j,reg,control,work)

def shift(z,m,d,reg,control,work):
    seen=set();d%=m
    if not d:return
    for a in range(m):
        if a in seen:continue
        cyc=[];x=a
        while x not in seen:seen.add(x);cyc.append(x);x=(x+d)%m
        for b in cyc[1:]:transposition(z,cyc[0],b,reg,control,work)

def phase_mark(z,reg,word,angle,flag,work):
    neg=[b for j,b in enumerate(reg) if not(word>>j&1)]
    if neg:z.x(neg)
    mcx(z,reg,flag,work);z.p(float(angle),flag);mcx(z,reg,flag,work)
    if neg:z.x(neg)

def residue_compute(w,m):
    t=(m-1).bit_length();p=list(range(w));q=list(range(w,2*w))
    a=list(range(2*w,2*w+t));b=list(range(2*w+t,2*w+2*t));flag=2*w+2*t
    sc=list(range(flag+1,flag+1+max(1,2*t-2)));z=QuantumCircuit(sc[-1]+1)
    # The search domain has p odd and its top bit set, q odd.
    for reg,constant,indices,source in ((a,(1+(1<<(w-1)))%m,range(1,w-1),p),(b,1,range(1,w),q)):
        for j,x in enumerate(reg):
            if constant>>j&1:z.x(x)
        for j in indices:shift(z,m,pow(2,j,m),reg,source[j],sc)
    return z,a,b,flag,sc

def penalty(w,N,m,angle,kind):
    U,a,b,flag,sc=residue_compute(w,m);z=U.copy();t=len(a)
    if kind=="binary":
        # phase zero for satisfied, -angle for every mismatching residue
        z.global_phase=-angle
        for x in range(m):
            for y in range(m):
                if (x*y-N)%m==0:phase_mark(z,a+b,x|(y<<t),angle,flag,sc)
    else:
        # Two quadratures are retained in a real cosine cost; this is
        # a nonlinear per-modulus phase, not the earlier linear residual.
        for x in range(m):
            for y in range(m):
                d=(x*y-N)%m;c=1-math.cos(2*math.pi*d/m)
                if d:phase_mark(z,a+b,x|(y<<t),-angle*c,flag,sc)
    z.compose(U.inverse(),inplace=True);return z

def gatecount(z):
    o=z.count_ops();assert set(o)<=set(("x","cx","ccx","p"))
    return dict(qubits=z.num_qubits,depth=z.depth(),cx=int(o.get("cx",0)),ccx=int(o.get("ccx",0)),
                p=int(o.get("p",0)),cx_proxy=int(o.get("cx",0))+6*int(o.get("ccx",0)))

def verify(w,N):
    U,_,regs=low_lift(w,N);n=U.num_qubits;err=0.;jobs=0
    for m in (3,5,7):
        R,a,b,flag,sc=residue_compute(w,m);ops=lift.bitops(R)
        for x in range(1<<(w-2)):
            p=(1<<(w-1))+1+2*x;q=N*pow(p,-1,1<<w)%(1<<w)
            got,_=lift.eval_ops(ops,p|(q<<w));want=p|(q<<w)|((p%m)<<(2*w))|((q%m)<<(2*w+len(a)))
            assert got==want,(w,m,p,q,got,want)
        for kind in ("binary","cos"):
            P=penalty(w,N,m,.237,kind)
            A=QuantumCircuit(n+P.num_qubits-2*w);A.x([0,w-1]);A.h(range(1,w-1))
            A.compose(U,range(n),inplace=True);A.compose(P,list(range(2*w))+list(range(n,A.num_qubits)),inplace=True)
            A.compose(U.inverse(),range(n),inplace=True);st,_,_=sparse(A);assert len(st)==1<<(w-2)
            for x in range(1<<(w-2)):
                p=(1<<(w-1))+1+2*x;q=N*pow(p,-1,1<<w)%(1<<w);d=(p*q-N)%m
                c=int(d!=0) if kind=="binary" else 1-math.cos(2*math.pi*d/m)
                want=np.exp(-1j*.237*c)/math.sqrt(1<<(w-2));err=max(err,abs(st.get(p,0)-want))
            jobs+=1
    assert err<1e-8
    emit(kind="validation",width=w,N=N,circuits=jobs,amplitude_error=err,workspace_clean=True)

def cost(w,N,large=False):
    ms=moduli(w);U,read,_=low_lift(w,N);uc=lift.counts(U);rd=lift.counts(read)
    cr={};kinds=("binary",) if large else ("binary","cos")
    for m in ms:
        for kind in kinds:
            z=penalty(w,N,m,.219,kind);c=gatecount(z);cr[(m,kind)]=c["cx_proxy"]
            emit(kind="syndrome_cost",width=w,N=str(N),modulus=m,phase_kind=kind,**c)
    emit(kind="resources",width=w,N=str(N),moduli=ms,product=str(math.prod(ms)),low_lift=uc,readout=rd,
         total_binary_pass=2*uc["cx_6_per_toffoli"]+sum(cr[(m,"binary")] for m in ms),
         max_modular_workspace=max(2*(m-1).bit_length()+1+max(1,2*(m-1).bit_length()-2) for m in ms))
    if large:return
    ripple=lift.counts(wave.phase_stream(w,N,w,[.19]*w))["cx_6_per_toffoli"]
    _,rread,g=resources(w,N)
    return dict(ms=ms,syndrome=cr,low=uc["cx_6_per_toffoli"],read=rd["cx_6_per_toffoli"],ripple=ripple,rread=rread,grover=g)

def build(w,N,ms):
    delta,target,err,driver=model_data(w,N)
    residue=np.array([((delta*(1<<w))%m) for m in ms]).T
    assert np.array_equal(np.all(residue==0,axis=1),target)
    return delta,target,err,driver,residue

def configs():
    yield ("ripple","binary",1.,0,1)
    for k in ("binary","cos"):
        for scale in (.5,1.,2.):
            yield ("all",k,scale,0,1)
            for cycle in (2,3):
                yield ("interleave",k,scale,0,cycle)
            for interval in (2,4):
                yield ("hybrid",k,scale,interval,1)

def evaluate(w,L,T,omega,cfg,data,c):
    mode,kind,scale,interval,cycle=cfg;_,target,err,driver,res=data;ms=c["ms"]
    beta,G=pulse(w,L,T,omega);a=np.ones(len(target),complex)/math.sqrt(len(target))
    diag=(res!=0).astype(float) if kind=="binary" else 1-np.cos(2*np.pi*res/np.array(ms)[None,:])
    cx=0;crt_passes=0;ripple_passes=0
    for j in range(L):
        if mode=="ripple" or (mode=="hybrid" and j%interval==0):
            a*=np.exp(-1j*(err@G[j]));cx+=c["ripple"];ripple_passes+=1
        else:
            ids=list(range(j%cycle,len(ms),cycle)) if mode=="interleave" else list(range(len(ms)))
            if not ids:ids=[j%len(ms)]
            # Equal approximate phase exposure to w Hamming bits; actual
            # penalty is independent congruence disagreement.
            norm=sum((1-1/ms[i]) if kind=="binary" else 1. for i in ids)
            a*=np.exp(-1j*scale*G[j].mean()*w/(2*norm)*diag[:,ids].sum(axis=1))
            cx+=2*c["low"]+sum(c["syndrome"][(ms[i],kind)] for i in ids);crt_passes+=1
        a=fwht(fwht(a[None,:])*np.exp(-1j*beta[j]*driver)[None,:])[0]
    p=float(np.sum(abs(a[target])**2));assert abs(np.vdot(a,a).real-1)<1e-8
    cx+=L*(w-2)*(w-3)+min(c["read"],c["rread"])
    return dict(success=p,cx=cx,expected=cx/max(p,1e-12),grover=c["grover"],
                ratio=cx/max(p,1e-12)/c["grover"],crt_passes=crt_passes,ripple_passes=ripple_passes)

def new_test(w):
    # Exclude all prior cohorts including DCP. Reproduce its generator.
    used={n for _,n in TRAIN+HOLDOUT+new_cases()+old_holdout()+dev_cases()}|set(heldout(w))
    ps=[p for p in range((1<<(w-1))+1,1<<w,2) if prime(p)]
    rng=random.Random(20270119+w);old=[]
    while len(old)<3:
        p,q=rng.sample(ps,2);n=p*q
        if n not in used:used.add(n);old.append(n)
    rng=random.Random(20270201+w);out=[]
    while len(out)<3:
        p,q=rng.sample(ps,2);n=p*q
        if n not in used:used.add(n);out.append(n)
    return old,out

def main(w,N,large):
    begin=time.monotonic()
    if large:cost(w,N,True);return
    if w<=6:verify(w,N);cost(w,N);return
    dev,hold=new_test(w);omega=np.median([spectral(ww,nn,2,model(ww,nn,2))[1] for ww,nn in TRAIN],axis=0)
    budget=[(12,8.),(24,12.),(32,16.)];cs=list(configs());scores={}
    for N in dev:
        c=cost(w,N);data=build(w,N,c["ms"])
        for L,T in budget:
            for cfg in cs:
                z=evaluate(w,L,T,omega,cfg,data,c);scores.setdefault((L,T,cfg),[]).append(z["ratio"])
    frozen={mode:min((k for k in scores if k[2][0]==mode),key=lambda k:np.mean(scores[k])) for mode in ("ripple","all","interleave","hybrid")}
    emit(kind="frozen",width=w,dev=dev,holdout=hold,selected=frozen,
         dev_ratios={k:float(np.mean(scores[v])) for k,v in frozen.items()})
    for N in hold:
        c=cost(w,N);data=build(w,N,c["ms"]);res=data[-1]
        emit(kind="alias_audit",width=w,N=N,moduli=c["ms"],prefix_counts=[int(np.sum(np.all(res[:,:j]==0,axis=1))) for j in range(1,len(c["ms"])+1)])
        for mode,(L,T,cfg) in frozen.items():
            z=evaluate(w,L,T,omega,cfg,data,c);emit(kind="holdout",width=w,N=N,mode=mode,L=L,T=T,config=cfg,**z)
    emit(kind="summary",width=w,elapsed=time.monotonic()-begin,configs=len(cs),holdout_count=len(hold),simulation_only=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--width",type=int,required=True);p.add_argument("--N",type=int,default=899);p.add_argument("--resource-only",action="store_true");a=p.parse_args();main(a.width,a.N,a.resource_only)
