"""Cost-weighted persistent CCI wave; frozen schedules and new heldouts.

Keep the exact quotient/product invariant. Select a reversible cut for each
mixer: partial suffix repair or whole lift inverse/forward, whichever costs less.
No measured bits, classical factors, or target positions enter the schedule.
Compare the exact same logical schedule with and without the persistent cache.
"""
import argparse, itertools, math, random, time
import numpy as np
import qrr_cci_lookup_free_carry_lift as lift
import qrr_cci_wave_mixer as wave
from qrr_cci_persistent_carry_cache import partial_strip, cleanup, windows, verify_basis, exact_superposition, emit
from qrr_cci_wave_subharmonic import TRAIN,HOLDOUT,GRID,model,spectral,resources,prime,new_cases
from qrr_cci_wave_phase_locked import new_holdout as dev_cases
from qrr_cci_wave_recursive_resonance import new_holdout as old_holdout

def heldout(w):
    rng=random.Random(20270107+w)
    used={n for _,n in TRAIN+HOLDOUT+new_cases()+old_holdout()+dev_cases()}
    ps=[p for p in range((1<<(w-1))+1,1<<w,2) if prime(p)]
    out=[]
    while len(out)<3:
        p,q=rng.sample(ps,2);n=p*q
        if n not in used:used.add(n);out.append(n)
    return out

def pulse(w,L,T,omega):
    t=(np.arange(L)+.5)/L;dt=T/L;freq=np.interp(t,GRID,omega)
    q=.375*(np.cumsum(freq*dt)-.5*freq*dt)+1.5*math.pi
    base=dt*(1-t);b=base*(1+.25*(np.cos(q)+np.cos(2*q+math.pi/2)));b*=base.sum()/b.sum()
    gam=dt*t;j=np.arange(w)[None,:];center=t[:,None]*(w-1)
    env=.35+.65*np.exp(-.5*((j-center)/max(1,w/4))**2)
    G=gam[:,None]*(1-.25*env*np.sin(q[:,None]+math.pi*j/max(1,w-1)));G*=gam.sum()/G.sum(axis=0)
    return b,G

def masks(bits):
    return tuple(sum(1<<(b-1) for b in sub) for k in (1,2) for sub in itertools.combinations(bits,k))

def schedule(w,L,cfg,price):
    mode,size,period,alpha,order,comp=cfg
    allbits=tuple(range(1,w-1));ws=windows(w,min(size,w-2))
    if mode=="full":return [allbits]*L
    if mode=="round":return [ws[i%len(ws)] for i in range(L)]
    if mode=="suffix":
        # Global passes keep all regions connected; cheap suffixes fill gaps.
        cheap=sorted(ws,key=lambda b:price[b])[:max(1,(len(ws)+1)//2)]
        if order=="early":idx=set(range(0,L,period))
        elif order=="late":idx=set(range(period-1,L,period))
        else:idx=set(range(0,L,period))|{L-1}
        return [allbits if i in idx else cheap[i%len(cheap)] for i in range(L)]
    # Weighted fair queuing: every region receives a positive share.
    # Whole-register coupling is mandatory at a fixed cadence.
    weights=np.array([price[b]**(-alpha) for b in ws],float);weights/=weights.sum()
    served=np.zeros(len(ws));out=[]
    for i in range(L):
        if i%period==0 or i==L-1:out.append(allbits);continue
        k=int(np.argmax(weights*(served.sum()+1)-served));served[k]+=1;out.append(ws[k])
    return out

def angles(seq,beta,r,comp):
    ss=[masks(x) for x in seq]
    if not comp:return [(mm,np.full(len(mm),beta[i]*r/len(mm))) for i,mm in enumerate(ss)]
    total=float(beta.sum());expo={}
    for mm,b in zip(ss,beta):
        for m in mm:expo[m]=expo.get(m,0.)+float(b)
    # Partial compensation spreads the fixed total driver budget among
    # under-visited terms without arbitrarily large rare-pulse rotations.
    out=[]
    for mm,b in zip(ss,beta):
        a=np.array([b*min(comp,total/expo[m]) for m in mm]);out.append((mm,a))
    norm=total*r/sum(a.sum() for _,a in out)
    return [(mm,a*norm) for mm,a in out]

def configurations(w):
    r=w-2
    yield ("full",r,1,0,"spread",0)
    for size in (2,3,4):
        yield ("round",size,1,0,"spread",0)
        for period in (2,4,8):
            for comp in (0,3):
                yield ("suffix",size,period,1,"spread",comp)
                for alpha in (.5,1.5):
                    yield ("weighted",size,period,alpha,"spread",comp)
        for order in ("early","late"):
            yield ("suffix",size,4,1,order,0)

def prepare(w,N):
    U,adds,regs=lift.lift(w,N,w);r=w-2
    full=2*lift.counts(U)["cx_6_per_toffoli"]
    start=full//2;end=lift.counts(cleanup(w,adds,regs))["cx_6_per_toffoli"]
    phase=lift.counts(wave.phase_stream(w,N,w,[.21]*w))["cx_6_per_toffoli"]
    _,read,grover=resources(w,N)
    groups={tuple(range(1,w-1))}
    for size in (2,3,4):groups.update(windows(w,min(size,r)))
    prices={};partial={}
    for bits in sorted(groups):
        z=partial_strip(w,N,bits,U,adds,regs)
        c=2*lift.counts(z)["cx_6_per_toffoli"];partial[bits]=c
        prices[bits]=min(c,full)
        if w<=6:
            verify_basis(w,N,U,z,bits,list(range(1,1<<w,2)),regs)
            exact_superposition(w,N,U,z,bits,regs)
    xs=np.arange(1<<r);err=np.array([wave.diag(N,w,int(x)) for x in xs]);target=err.sum(axis=1)==0;assert target.sum()==2
    return dict(xs=xs,err=err,target=target,prices=prices,partial=partial,start=start,end=end,phase=phase,read=read,grover=grover,full=full)

def evaluate(w,N,m,L,T,omega,cfg,prepared=None):
    beta,G=pulse(w,L,T,omega);seq=schedule(w,L,cfg,m["prices"]);aa=angles(seq,beta,w-2,cfg[-1]);xs=m["xs"]
    phases=prepared if prepared is not None else np.exp(-1j*(G@m["err"].T))
    a=np.ones(len(xs),complex)/math.sqrt(len(xs));mixcost=0;cachecost=m["start"]+m["end"];rawcost=cachecost
    for i,(bits,(mm,theta)) in enumerate(zip(seq,aa)):
        a*=phases[i]
        for mask,t in zip(mm,theta):a=np.cos(t)*a+1j*np.sin(t)*a[xs^mask]
        mc=len(bits)*(len(bits)-1);mixcost+=mc
        cachecost+=m["prices"][bits]+mc;rawcost+=m["partial"][bits]+mc
    p=float(np.sum(abs(a[m["target"]])**2));assert abs(np.vdot(a,a).real-1)<1e-8
    rebuild=L*m["phase"]+m["read"]+mixcost
    return dict(success=p,live_cx=cachecost,raw_partial_cx=rawcost,rebuild_cx=rebuild,
                expected_live=cachecost/max(p,1e-12),expected_rebuild=rebuild/max(p,1e-12),
                grover=m["grover"],ratio=cachecost/max(p,1e-12)/m["grover"],
                matched_cache_saving=1-cachecost/rebuild,
                full_updates=sum(m["partial"][b]>=m["full"] for b in seq),
                bit_visits=[sum(j in b for b in seq) for j in range(1,w-1)],schedule=seq)

def main(w):
    begin=time.monotonic()
    omega=np.median([spectral(ww,nn,2,model(ww,nn,2))[1] for ww,nn in TRAIN],axis=0)
    dev=[n for ww,n in dev_cases() if ww==w]
    if not dev:dev=[899 if w==5 else 1591]
    hold=heldout(w)
    assert not set(dev)&set(hold)
    configs=list(configurations(w));budgets=[(12,8.),(24,12.),(32,16.)]
    # Fixed selection on old cases only, then independently evaluate new cases.
    scores={};reference={}
    for N in dev:
        m=prepare(w,N)
        for L,T in budgets:
            _,G=pulse(w,L,T,omega);ph=np.exp(-1j*(G@m["err"].T))
            for cfg in configs:
                a=evaluate(w,N,m,L,T,omega,cfg,ph)
                scores.setdefault((L,T,cfg),[]).append(a["ratio"])
                if cfg[0]=="full":reference.setdefault((L,T,cfg),[]).append(a["expected_rebuild"]/a["grover"])
    frozen={}
    for mode in ("suffix","weighted","round"):
        choices=[k for k in scores if k[2][0]==mode]
        frozen[mode]=min(choices,key=lambda k:np.mean(scores[k]))
    frozen["full_rebuild"]=min(reference,key=lambda k:np.mean(reference[k]))
    emit(kind="frozen",width=w,dev=dev,holdout=hold,choices=frozen,
         dev_ratios={name:float(np.mean(reference[k] if name=="full_rebuild" else scores[k])) for name,k in frozen.items()})
    for N in hold:
        m=prepare(w,N)
        emit(kind="resources",width=w,N=N,full=m["full"],cuts=[dict(bits=b,partial=m["partial"][b],hybrid=m["prices"][b]) for b in sorted(m["prices"])])
        for name,(L,T,cfg) in frozen.items():
            result=evaluate(w,N,m,L,T,omega,cfg)
            emit(kind="holdout",width=w,N=N,mode=name,L=L,T=T,cfg=cfg,**result)
            if name!="full_rebuild":
                ref=evaluate(w,N,m,L,T,omega,("full",w-2,1,0,"spread",0))
                emit(kind="matched_full",width=w,N=N,mode=name,L=L,T=T,**ref)
    emit(kind="summary",width=w,elapsed=time.monotonic()-begin,dev_count=len(dev),holdout_count=len(hold),simulation_only=True,configs=len(configs))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--width",type=int,required=True);main(p.parse_args().width)
