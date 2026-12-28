"""CCI phase-debt recurrence: fewer full carry passes, same intended
primary integrated phase dose. Missing bit phases are reassigned to a
later/nearest available pass; this is a precomputed pulse schedule,
not measurement or a claim of equivalent noncommuting dynamics.
Fused arithmetic and Grover baseline are unchanged.
"""
import argparse,math,random,time,itertools
import numpy as np
from qiskit import QuantumCircuit
import qrr_cci_wave_mixer as wave
from qrr_cci_sparse_verify import sparse
from qrr_cci_distributed_carry_syndromes import penalty,new_test
from qrr_cci_fused_known_carry import fused,resource,PIN,holdout as previous
from qrr_cci_secondary_phase_lock import schedule,batch,build,new_cohort
from qrr_cci_cheap_syndrome_reinforcement import fresh
from qrr_cci_adaptive_carry_resonance import pulse,heldout
from qrr_cci_wave_subharmonic import TRAIN,HOLDOUT,GRID,model,spectral,fwht,prime,new_cases
from qrr_cci_wave_phase_locked import new_holdout as dev_cases
from qrr_cci_wave_recursive_resonance import new_holdout as old_holdout
from qrr_cci_persistent_carry_cache import emit

def new_hold(w):
    a,b=new_cohort(w);c,d=fresh(w);e,f=new_test(w);dev=previous(w)
    used={n for _,n in TRAIN+HOLDOUT+new_cases()+old_holdout()+dev_cases()}|set(heldout(w))|set(a)|set(b)|set(c)|set(d)|set(e)|set(f)|set(dev)
    ps=[p for p in range((1<<(w-1))+1,1<<w,2) if prime(p)]
    rng=random.Random(20270313+w);out=[]
    while len(out)<3:
        p,q=rng.sample(ps,2);n=p*q
        if n not in used:used.add(n);out.append(n)
    return dev,out

def configs():
    yield ("pinned",1,1.,0.,0.,"next")
    for period in (2,3,4,6):
        for prefix in (0.,.33,.67):
            for debt in (0.,.5,1.):
                for strength in (.25,.75):
                    yield ("sparse",period,prefix,debt,strength,"next")
            for strength in (.25,.75):yield ("sparse",period,prefix,1.,strength,"nearest")
    # Full-phase budget matched, but retain the old cheap channel only.
    for period in (2,3,4):
        for prefix in (0.,.5):yield ("sparse",period,prefix,1.,0.,"next")

def plan(w,L,T,omega,pin,cfg):
    primary,alpha,oldfull=schedule(w,L,T,omega,pin);beta,G=pulse(w,L,T,omega)
    want=primary[:,None]*G
    name,period,prefix,debt,strength,route=cfg
    active=np.where(oldfull,w,0)
    if name=="pinned":return beta,want,alpha,active,0.
    ids=np.flatnonzero(oldfull)
    for ix,j in enumerate(ids):
        if (ix+1)%period!=0 and j!=ids[-1]:active[j]=min(w-1,int(math.ceil(prefix*w)))
    out=want.copy()
    for bit in range(w):
        valid=np.flatnonzero(active>bit);assert len(valid)>0
        for j in np.flatnonzero(active<=bit):
            g=out[j,bit];out[j,bit]=0.
            if not g:continue
            if route=="nearest":k=min(valid,key=lambda k:(abs(int(k)-int(j)),int(k)))
            else:
                later=valid[valid>=j];k=int(later[0]) if len(later) else int(valid[-1])
            out[k,bit]+=debt*g
    omitted=(active<w)&oldfull
    alpha=alpha.copy();alpha[omitted]+=strength
    err=float(np.max(abs(out.sum(axis=0)-want.sum(axis=0))))
    if debt==1.:assert err<1e-10
    return beta,out,alpha,active,err

def sim(w,L,T,omega,pin,cs,data,c):
    target,err,driver,D=data
    plans=[plan(w,L,T,omega,pin,k) for k in cs];beta=plans[0][0]
    gam=np.array([p[1] for p in plans]);alpha=np.array([p[2] for p in plans]);active=np.array([p[3] for p in plans])
    _,G=pulse(w,L,T,omega);sy=G.mean(axis=1)[:,None]*(w/(2*(1-1/3)))*D[None,:]
    a=np.ones((len(cs),len(target)),complex)/math.sqrt(len(target))
    for j in range(L):
        a*=np.exp(-1j*(gam[:,j,:]@err.T+alpha[:,j,None]*sy[j]))
        a=fwht(fwht(a)*np.exp(-1j*beta[j]*driver)[None,:])
    assert np.max(abs(np.sum(abs(a)**2,axis=1)-1))<1e-8
    p=np.sum(abs(a[:,target])**2,axis=1)
    out=[]
    for i,cfg in enumerate(cs):
        cx=sum(c["ripple"][int(k)] if k else 2*c["low"] for k in active[i])+int(np.sum(abs(alpha[i])>1e-13))*c["cc"][3]+L*(w-2)*(w-3)+c["read"]
        out.append(dict(success=float(p[i]),cx=int(cx),expected=float(cx/max(p[i],1e-12)),grover=c["grover"],ratio=float(cx/max(p[i],1e-12)/c["grover"]),
              full_passes=int(np.sum(active[i]==w)),prefix_passes=int(np.sum((active[i]>0)&(active[i]<w))),cheap_passes=int(np.sum(active[i]==0)),
              syndrome_passes=int(np.sum(abs(alpha[i])>1e-13)),dose_error=plans[i][4]))
    return out

def evaluate(w,L,T,omega,pin,cs,data,c):
    out=[]
    for i in range(0,len(cs),24):out.extend(sim(w,L,T,omega,pin,cs[i:i+24],data,c))
    return out

def joint(w,N,k,angles,modangle):
    U,_,regs=fused(w,N,k);n=U.num_qubits;P=penalty(w,N,3,modangle,"binary")
    z=QuantumCircuit(n+P.num_qubits-2*w);z.compose(U,range(n),inplace=True)
    for j,g in enumerate(angles,w):
        b=regs[2][j]
        if N>>j&1:z.x(b)
        z.p(-float(g),b)
        if N>>j&1:z.x(b)
    z.compose(P,list(range(2*w))+list(range(n,z.num_qubits)),inplace=True)
    z.compose(U.inverse(),range(n),inplace=True);return z

def verify(w,N):
    r=w-2;L=4;T=3.;omega=np.ones_like(GRID);pin=("locked","early",.5,.75,math.pi,"add")
    cfg=("sparse",2,.33,1.,.25,"next");beta,G,alpha,active,err=plan(w,L,T,omega,pin,cfg)
    _,GG=pulse(w,L,T,omega);target,mismatch,driver,D=build(w,N)
    Qs=[joint(w,N,int(k),list(G[j,:k]),float(alpha[j]*GG[j].mean()*w/(2*(1-1/3)))) for j,k in enumerate(active)]
    A=QuantumCircuit(max(q.num_qubits for q in Qs));A.x([0,w-1]);A.h(range(1,w-1))
    a=np.ones(1<<r,complex)/math.sqrt(1<<r);xs=np.arange(len(a))
    masks=[sum(1<<b for b in ids) for k in (1,2) for ids in itertools.combinations(range(r),k)]
    for j,Q in enumerate(Qs):
        A.compose(Q,range(Q.num_qubits),inplace=True)
        a*=np.exp(-1j*(mismatch@G[j]+alpha[j]*GG[j].mean()*w/(2*(1-1/3))*D))
        t=beta[j]*r/len(masks)
        for mask in masks:
            A.compose(wave.mixer(w,N,0,mask,t),range(w),inplace=True);a=np.cos(t)*a+1j*np.sin(t)*a[xs^mask]
    st,_,_=sparse(A);expected={(1<<(w-1))+1+2*x:v for x,v in enumerate(a)}
    e=max(abs(st.get(z,0)-expected.get(z,0)) for z in set(st)|set(expected));assert e<1e-8
    emit(kind="validation",width=w,N=N,amplitude_error=e,dose_error=err,workspace_clean=True)

def main(w,N):
    begin=time.monotonic()
    if w<=6:verify(w,N);return
    dev,hold=new_hold(w);omega=np.median([spectral(ww,nn,2,model(ww,nn,2))[1] for ww,nn in TRAIN],axis=0)
    _,c=resource(w,dev[0]);L0,T0,pin=PIN[w];cs=list(configs());scores={};pscores={}
    budgets=sorted(set([(L0,T0),(12,8.),(16,8.),(20,10.),(24,12.),(32,16.)]))
    for N in dev:
        data=build(w,N)
        for L,T in budgets:
            for cfg,z in zip(cs,evaluate(w,L,T,omega,pin,cs,data,c)):
                k=(L,T,cfg);scores.setdefault(k,[]).append(z["ratio"]);pscores.setdefault(k,[]).append(z["success"])
    def best(test):return min((k for k in scores if test(k)),key=lambda k:np.mean(scores[k]))
    frozen={"pinned":(L0,T0,cs[0]),"best_pinned":best(lambda k:k[2][0]=="pinned"),
            "full_debt":best(lambda k:k[2][0]=="sparse" and k[2][3]==1),
            "no_debt":best(lambda k:k[2][0]=="sparse" and k[2][3]==0),
            "best_sparse":best(lambda k:k[2][0]=="sparse")}
    emit(kind="frozen",width=w,dev=dev,holdout=hold,selected=frozen,dev_ratios={k:float(np.mean(scores[v])) for k,v in frozen.items()})
    for N in hold:
        data=build(w,N)
        for mode,(L,T,cfg) in frozen.items():
            z=sim(w,L,T,omega,pin,[cfg],data,c)[0]
            emit(kind="holdout",width=w,N=N,mode=mode,L=L,T=T,config=cfg,**z)
            if mode=="best_sparse":
                z=sim(w,L,T,omega,pin,[cs[0]],data,c)[0]
                emit(kind="matched_pinned",width=w,N=N,L=L,T=T,**z)
    emit(kind="summary",width=w,elapsed=time.monotonic()-begin,configs=len(cs),holdout_count=len(hold),simulation_only=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--width",type=int,required=True);p.add_argument("--N",type=int,default=899);a=p.parse_args();main(a.width,a.N)
