"""Phase-locked modulo-three reinforcement of the existing CCI-Wave.
No additional candidate table or learned factors. The second constraint
is a nonlinear modular syndrome sharing the primary arithmetic lift.
Learn pulse envelopes on prior holdouts; test disjoint new semiprimes.
"""
import argparse,itertools,math,random,time
import numpy as np
from qiskit import QuantumCircuit
import qrr_cci_wave_mixer as wave
from qrr_cci_sparse_verify import sparse
from qrr_cci_deferred_carry_phase import model_data
from qrr_cci_adaptive_carry_resonance import pulse,heldout
from qrr_cci_distributed_carry_syndromes import new_test
from qrr_cci_cheap_syndrome_reinforcement import cost,joint,fresh
from qrr_cci_wave_subharmonic import TRAIN,HOLDOUT,GRID,model,spectral,fwht,prime,new_cases
from qrr_cci_wave_phase_locked import new_holdout as dev_cases
from qrr_cci_wave_recursive_resonance import new_holdout as old_holdout
from qrr_cci_persistent_carry_cache import emit

def new_cohort(w):
    prev,dev=fresh(w);a,b=new_test(w)
    used={n for _,n in TRAIN+HOLDOUT+new_cases()+old_holdout()+dev_cases()}|set(heldout(w))|set(a)|set(b)|set(prev)|set(dev)
    ps=[p for p in range((1<<(w-1))+1,1<<w,2) if prime(p)]
    rng=random.Random(20270221+w);hold=[]
    while len(hold)<3:
        p,q=rng.sample(ps,2);N=p*q
        if N not in used:used.add(N);hold.append(N)
    return dev,hold

def cfgs():
    # kind, envelope, amplitude, frequency, phase offset, allocation
    yield ("full","all",0.,0.,0.,"add")
    for env in ("early","all","taper"):
        for amp in (.125,.25,.5):
            for allocation in ("add","share"):
                yield ("static",env,amp,0.,0.,allocation)
    for env in ("early","taper","all"):
        for amp in (.25,.5):
            for freq in (.1875,.375,.75):
                for offset in (0.,math.pi/2,math.pi,1.5*math.pi):
                    for kind in ("locked","signed"):
                        yield (kind,env,amp,freq,offset,"add")
    for amp in (.25,.5):
        for freq in (.375,.75):
            for offset in (0.,math.pi):
                yield ("locked","early",amp,freq,offset,"share")
                yield ("signed","early",amp,freq,offset,"share")
    for amp in (.25,.5,1.):
        yield ("warm","early",amp,0.,0.,"add")
        for offset in (0.,math.pi):yield ("warm_locked","all",amp,.375,offset,"add")

def schedule(w,L,T,omega,c):
    kind,env,amp,f,off,allocation=c;t=(np.arange(L)+.5)/L;dt=T/L
    freq=np.interp(t,GRID,omega);clock=np.cumsum(freq*dt)-.5*freq*dt
    en=np.ones(L) if env=="all" else (t<.5).astype(float) if env=="early" else np.maximum(0.,1-2*t)
    alpha=amp*en
    if kind in ("locked","warm_locked"):alpha*=.5*(1+np.cos(f*clock+off))
    if kind=="signed":alpha*=np.cos(f*clock+off)
    k=np.ones(L,dtype=bool);primary=np.ones(L)
    if allocation=="share":primary-=abs(alpha)
    if kind in ("warm","warm_locked"):
        early=t<.25;k[early]=False;primary[early]=0.;alpha[early]=amp
        if kind=="warm":alpha[~early]=0.
    return primary,alpha,k

def build(w,N):
    delta,target,err,driver=model_data(w,N)
    D=((delta*(1<<w))%3!=0).astype(float)
    return target,err,driver,D

def batch(w,L,T,omega,configs,data,c):
    target,err,driver,D=data;beta,G=pulse(w,L,T,omega)
    sc=[schedule(w,L,T,omega,k) for k in configs];primary=np.array([x[0] for x in sc]);alpha=np.array([x[1] for x in sc]);full=np.array([x[2] for x in sc])
    # Same total physical evolution time and primary resonance profile.
    base=G@err.T;sy=G.mean(axis=1)[:,None]*(w/(2*(1-1/3)))*D[None,:]
    a=np.ones((len(configs),len(target)),complex)/math.sqrt(len(target))
    for j in range(L):
        a*=np.exp(-1j*(primary[:,j,None]*base[j]+alpha[:,j,None]*sy[j]))
        a=fwht(fwht(a)*np.exp(-1j*beta[j]*driver)[None,:])
    assert np.max(abs(np.sum(abs(a)**2,axis=1)-1))<1e-8
    p=np.sum(abs(a[:,target])**2,axis=1)
    fullcount=full.sum(axis=1);sycount=(abs(alpha)>1e-13).sum(axis=1)
    cx=fullcount*c["ripple"][w]+(L-fullcount)*2*c["low"]+sycount*c["cc"][3]+L*(w-2)*(w-3)+c["read"]
    out=[]
    for i in range(len(configs)):
        out.append(dict(success=float(p[i]),cx=int(cx[i]),expected=float(cx[i]/max(p[i],1e-12)),grover=c["grover"],
             ratio=float(cx[i]/max(p[i],1e-12)/c["grover"]),full_passes=int(fullcount[i]),syndrome_passes=int(sycount[i]),
             secondary_signed_dose=float(np.sum(alpha[i]*G.mean(axis=1))),secondary_absolute_dose=float(np.sum(abs(alpha[i])*G.mean(axis=1)))))
    return out

def evaluate(w,L,T,omega,cs,data,c):
    out=[]
    for i in range(0,len(cs),24):out.extend(batch(w,L,T,omega,cs[i:i+24],data,c))
    return out

def verify(w,N):
    r=w-2;target,err,driver,D=build(w,N);omega=np.ones_like(GRID);L=3;T=2.5
    cfg=("signed","all",.5,.375,math.pi,"add");primary,alpha,full=schedule(w,L,T,omega,cfg);beta,G=pulse(w,L,T,omega)
    Qs=[joint(w,N,w,list(primary[j]*G[j]),(3,),float(alpha[j]*G[j].mean()*w/(2*(1-1/3)))) for j in range(L)]
    A=QuantumCircuit(max(q.num_qubits for q in Qs));A.x([0,w-1]);A.h(range(1,w-1))
    a=np.ones(1<<r,complex)/math.sqrt(1<<r);xs=np.arange(len(a))
    masks=[sum(1<<b for b in ids) for k in (1,2) for ids in itertools.combinations(range(r),k)]
    for j,Q in enumerate(Qs):
        A.compose(Q,range(Q.num_qubits),inplace=True)
        a*=np.exp(-1j*(primary[j]*(err@G[j])+alpha[j]*G[j].mean()*w/(2*(1-1/3))*D))
        b=beta[j]*r/len(masks)
        for mask in masks:
            A.compose(wave.mixer(w,N,0,mask,b),range(w),inplace=True);a=np.cos(b)*a+1j*np.sin(b)*a[xs^mask]
    st,_,_=sparse(A);exp={(1<<(w-1))+1+2*x:v for x,v in enumerate(a)}
    e=max(abs(st.get(z,0)-exp.get(z,0)) for z in set(st)|set(exp));assert e<1e-8
    emit(kind="validation",width=w,N=N,max_amplitude_error=e,workspace_clean=True,signed_phase_checked=True)

def main(w,N,large):
    begin=time.monotonic()
    if large:cost(w,N,True);return
    if w<=6:verify(w,N);return
    dev,hold=new_cohort(w);omega=np.median([spectral(ww,nn,2,model(ww,nn,2))[1] for ww,nn in TRAIN],axis=0)
    cs=list(cfgs());budgets=[(12,8.),(16,8.),(20,10.),(24,12.),(32,16.)];scores={};pscores={}
    for N in dev:
        c=cost(w,N);data=build(w,N)
        for L,T in budgets:
            for cfg,z in zip(cs,evaluate(w,L,T,omega,cs,data,c)):
                key=(L,T,cfg);scores.setdefault(key,[]).append(z["ratio"]);pscores.setdefault(key,[]).append(z["success"])
    cats=sorted(set(k[2][0] for k in scores))
    frozen={mode:min((k for k in scores if k[2][0]==mode),key=lambda k:np.mean(scores[k])) for mode in cats}
    frozen["dynamic_best"]=min((k for k in scores if k[2][0] in ("locked","signed","warm_locked")),key=lambda k:np.mean(scores[k]))
    frozen["dynamic_probability"]=max((k for k in scores if k[2][0] in ("locked","signed","warm_locked")),key=lambda k:np.mean(pscores[k]))
    # The prior successful early reinforcement, unchanged, is a pinned control.
    frozen["pinned_early"]=(24,12.,("static","early",.25,0.,0.,"add"))
    emit(kind="frozen",width=w,dev=dev,holdout=hold,selected=frozen,dev_cost={k:float(np.mean(scores[v])) for k,v in frozen.items()})
    for N in hold:
        c=cost(w,N);data=build(w,N)
        for mode,(L,T,cfg) in frozen.items():
            z=batch(w,L,T,omega,[cfg],data,c)[0]
            emit(kind="holdout",width=w,N=N,mode=mode,L=L,T=T,config=cfg,**z)
            if mode=="dynamic_best":
                ref=batch(w,L,T,omega,[("full","all",0.,0.,0.,"add")],data,c)[0]
                emit(kind="matched_full",width=w,N=N,L=L,T=T,**ref)
    emit(kind="summary",width=w,elapsed=time.monotonic()-begin,configs=len(cs),holdout_count=len(hold),simulation_only=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--width",type=int,required=True);p.add_argument("--N",type=int,default=899);p.add_argument("--resource-only",action="store_true");a=p.parse_args();main(a.width,a.N,a.resource_only)
