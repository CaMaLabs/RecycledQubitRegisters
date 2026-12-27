"""Cheap modular reinforcement for CCI-Wave.
Full, cheap-only, and joint bitwise/modular phase pulses use the same
logical driver. Joint pulses share one quotient/product lift and clean
all temporary modular ancillas. Parameters selected on prior cohort only.
"""
import argparse,math,random,time
import numpy as np
from qiskit import QuantumCircuit
import qrr_cci_lookup_free_carry_lift as lift
import qrr_cci_wave_mixer as wave
from qrr_cci_deferred_carry_phase import low_lift,model_data
from qrr_cci_adaptive_carry_resonance import pulse,heldout
from qrr_cci_distributed_carry_syndromes import penalty,gatecount,new_test
from qrr_cci_wave_subharmonic import TRAIN,HOLDOUT,GRID,model,spectral,resources,fwht,prime,new_cases
from qrr_cci_wave_phase_locked import new_holdout as dev_cases
from qrr_cci_wave_recursive_resonance import new_holdout as old_holdout
from qrr_cci_sparse_verify import sparse
from qrr_cci_persistent_carry_cache import emit
MS=(3,5,7)

def cost(w,N,large=False):
    U,R,_=low_lift(w,N);low=lift.counts(U)["cx_6_per_toffoli"];read=lift.counts(R)["cx_6_per_toffoli"]
    cc={m:gatecount(penalty(w,N,m,.19,"binary"))["cx_proxy"] for m in MS}
    if large:
        ks=[w]
    else:ks=list(range(1,w+1))
    rc={k:lift.counts(wave.phase_stream(w,N,k,[.19]*k))["cx_6_per_toffoli"] for k in ks}
    emit(kind="resources",w=w,N=str(N),low_rebuild=2*low,clean_read=read,modular=cc,full=rc[w],
         cheap_only={i:2*low+sum(cc[m] for m in MS[:i]) for i in (1,2,3)},
         shared_joint={i:rc[w]+sum(cc[m] for m in MS[:i]) for i in (1,2,3)})
    if large:return
    _,oldread,g=resources(w,N)
    return dict(low=low,read=read,cc=cc,ripple=rc,grover=g-oldread+read)

def joint(w,N,k,angles,mods,modangle):
    U,_,regs=lift.lift(w,N,k);n=U.num_qubits
    qs=[penalty(w,N,m,modangle,"binary") for m in mods]
    extra=max([0]+[q.num_qubits-2*w for q in qs]);z=QuantumCircuit(n+extra)
    z.compose(U,range(n),inplace=True)
    for j,v in enumerate(angles,w):
        b=regs[2][j]
        if N>>j&1:z.x(b)
        z.p(-float(v),b)
        if N>>j&1:z.x(b)
    for q in qs:z.compose(q,list(range(2*w))+list(range(n,n+q.num_qubits-2*w)),inplace=True)
    z.compose(U.inverse(),range(n),inplace=True)
    return z

def verify(w,N):
    r=w-2;delta,target,err,driver=model_data(w,N);maxerr=0.;count=0
    for k,mods in ((0,(3,)),(w,(3,5)),(w//2,(3,5,7))):
        angles=[.13+.019*j for j in range(k)];modangle=.271
        Q=joint(w,N,k,angles,mods,modangle)
        A=QuantumCircuit(Q.num_qubits);A.x([0,w-1]);A.h(range(1,w-1))
        A.compose(Q,inplace=True);A.compose(wave.mixer(w,N,0,1,.213),range(w),inplace=True)
        A.compose(Q,inplace=True)
        st,_,_=sparse(A)
        d=np.exp(-1j*(err[:,:k]@angles+modangle*sum(((delta*(1<<w))%m!=0).astype(float) for m in mods)))
        a=d/math.sqrt(1<<r);a=np.cos(.213)*a+1j*np.sin(.213)*a[np.arange(len(a))^1];a*=d
        expected={(1<<(w-1))+1+2*x:v for x,v in enumerate(a)}
        e=max(abs(st.get(z,0)-expected.get(z,0)) for z in set(st)|set(expected));maxerr=max(maxerr,e);count+=1
    assert maxerr<1e-8
    emit(kind="validation",width=w,N=N,circuits=count,amplitude_error=maxerr,workspace_clean=True)

def configs():
    yield ("full",0,0.,0.)
    for shape in (1.,2.,3.):yield ("prefix",0,0.,shape)
    for n in (1,2,3):
        for s in (.5,1.):
            for fraction in (.25,.5,.75):yield ("warmup",n,s,fraction)
            for every in (2.,4.):yield ("alternating",n,s,every)
        for s in (.25,.5):
            for every in (1.,2.):yield ("joint",n,s,every)
            yield ("joint_prefix",n,s,2.)
        for s in (.25,.5):yield ("reinforce_early",n,s,.5)

def active(w,t,shape):
    if shape==1:return max(1,min(w,math.ceil(t*w)))
    if shape==2:return max(1,min(w,math.ceil(math.sqrt(t)*w)))
    return max(1,min(w,math.ceil((.5+.5*t)*w)))

def plan(w,L,j,cfg):
    name,n,s,v=cfg;t=(j+.5)/L
    if name=="full":return w,0,1.,0.
    if name=="prefix":return active(w,t,v),0,1.,0.
    if name=="warmup":return (0,n,0.,s) if t<v else (w,0,1.,0.)
    if name=="alternating":return (w,0,1.,0.) if (j+1)%int(v)==0 or j==L-1 else (0,n,0.,s)
    if name=="joint":return (w,n,1-s,s) if j%int(v)==0 else (w,0,1.,0.)
    if name=="joint_prefix":return active(w,t,v),n,1-s,s
    return (w,n,1.,s) if t<v else (w,0,1.,0.)

def build(w,N):
    delta,target,err,driver=model_data(w,N)
    D=np.stack([((delta*(1<<w))%m!=0).astype(float) for m in MS],axis=1)
    return target,err,driver,D

def evaluate(w,L,T,omega,cfg,data,c):
    target,err,driver,D=data;beta,G=pulse(w,L,T,omega);a=np.ones(len(target),complex)/math.sqrt(len(target))
    cx=0;counts=[0,0,0];norms=[sum(1-1/m for m in MS[:n]) for n in (1,2,3)]
    for j in range(L):
        k,n,bs,ms=plan(w,L,j,cfg)
        v=bs*(err[:,:k]@G[j,:k]) if k else np.zeros(len(target))
        if n:v+=ms*G[j].mean()*w/(2*norms[n-1])*D[:,:n].sum(axis=1)
        a*=np.exp(-1j*v)
        a=fwht(fwht(a[None,:])*np.exp(-1j*beta[j]*driver)[None,:])[0]
        cx+=(c["ripple"][k] if k else 2*c["low"])+sum(c["cc"][m] for m in MS[:n])
        counts[2 if k and n else 0 if k else 1]+=1
    p=float(np.sum(abs(a[target])**2));assert abs(np.vdot(a,a).real-1)<1e-8
    cx+=L*(w-2)*(w-3)+c["read"]
    return dict(success=p,cx=cx,expected=cx/max(p,1e-12),grover=c["grover"],ratio=cx/max(p,1e-12)/c["grover"],
                exact_only=counts[0],cheap_only=counts[1],shared_joint=counts[2])

def fresh(w):
    old,dev=new_test(w);used={n for _,n in TRAIN+HOLDOUT+new_cases()+old_holdout()+dev_cases()}|set(heldout(w))|set(old)|set(dev)
    ps=[p for p in range((1<<(w-1))+1,1<<w,2) if prime(p)]
    rng=random.Random(20270209+w);hold=[]
    while len(hold)<3:
        p,q=rng.sample(ps,2);n=p*q
        if n not in used:used.add(n);hold.append(n)
    return dev,hold

def main(w,N,large):
    begin=time.monotonic()
    if large:cost(w,N,True);return
    if w<=6:verify(w,N);cost(w,N);return
    dev,hold=fresh(w);omega=np.median([spectral(ww,nn,2,model(ww,nn,2))[1] for ww,nn in TRAIN],axis=0)
    budgets=[(12,8.),(24,12.),(32,16.)];cs=list(configs());scores={};pscores={}
    for N in dev:
        c=cost(w,N);data=build(w,N)
        for L,T in budgets:
            for cfg in cs:
                z=evaluate(w,L,T,omega,cfg,data,c);key=(L,T,cfg)
                scores.setdefault(key,[]).append(z["ratio"]);pscores.setdefault(key,[]).append(z["success"])
    modes=sorted(set(k[2][0] for k in scores))
    frozen={mode:min((k for k in scores if k[2][0]==mode),key=lambda k:np.mean(scores[k])) for mode in modes}
    frozen["reinforced_best"]=min((k for k in scores if k[2][0] not in ("full","prefix")),key=lambda k:np.mean(scores[k]))
    frozen["reinforced_probability"]=max((k for k in scores if k[2][0] not in ("full","prefix")),key=lambda k:np.mean(pscores[k]))
    emit(kind="frozen",width=w,dev=dev,holdout=hold,selected=frozen,
         dev_ratios={k:float(np.mean(scores[v])) for k,v in frozen.items()})
    for N in hold:
        c=cost(w,N);data=build(w,N)
        for mode,(L,T,cfg) in frozen.items():
            z=evaluate(w,L,T,omega,cfg,data,c);emit(kind="holdout",width=w,N=N,mode=mode,L=L,T=T,config=cfg,**z)
            if mode=="reinforced_best":
                ref=evaluate(w,L,T,omega,("full",0,0.,0.),data,c)
                emit(kind="matched_full",width=w,N=N,L=L,T=T,**ref)
    emit(kind="summary",width=w,elapsed=time.monotonic()-begin,configs=len(cs),holdout_count=len(hold),simulation_only=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--width",type=int,required=True);p.add_argument("--N",type=int,default=899);p.add_argument("--resource-only",action="store_true");a=p.parse_args();main(a.width,a.N,a.resource_only)
