"""Phase-locked harmonic CCI-Wave.
Existing dual tones already share a phase clock. This audit isolates the
2:1 phase relation phi2 - 2*phi1, varies the fundamental/harmonic power
split, and synchronizes carry phase pulses in quadrature. Frozen choices
are tested on entirely new semiprimes, with equal-duration refinement.
"""
import math,random,itertools,time,json
import numpy as np
from qrr_cci_wave_subharmonic import TRAIN,HOLDOUT,GRID,model,spectral,fwht,spectrum_driver,resources,prime,new_cases,check_driver
from qrr_cci_wave_recursive_resonance import new_holdout as previous_holdout,build
DEV=previous_holdout()
BUDGETS=[(6,4.),(6,8.),(8,4.),(8,8.),(12,8.),(12,12.),(16,8.),(16,12.),(24,12.),(24,16.),(32,16.)]
def emit(**x):print(json.dumps(x,default=str),flush=True)
def new_holdout():
    rng=random.Random(20261229);used={n for _,n in TRAIN+HOLDOUT+new_cases()+DEV};out=[]
    for w in (8,9,10,11,12,13,14):
        ps=[x for x in range((1<<(w-1))+1,1<<w,2) if prime(x)]
        while sum(a==w for a,b in out)<3:
            p,q=rng.sample(ps,2);N=p*q
            if N not in used:used.add(N);out.append((w,N))
    return out
def mk(fam,f,phi,delta,eta,depth=.5,link=0,window=False):
    return dict(family=fam,f=f,phi=phi,delta=delta,eta=eta,depth=depth,link=link,window=window)
OLD=mk("locked",.25,1.5*math.pi,math.pi,.5)
LIN=mk("linear",0,0,0,0,0)
def configs():
    a=[LIN]
    for f,ph,depth in itertools.product((.25,.375,.5,.625,.75,1.),(0,math.pi/2,math.pi,1.5*math.pi),(.35,.5)):
        a.append(mk("single",f,ph,0,0,depth))
    for f,ph,d,eta in itertools.product((.1875,.25,.3125,.375,.4375),(0,1.5*math.pi),(0,math.pi/2,math.pi,1.5*math.pi),(.25,.5,.75)):
        a.append(mk("locked",f,ph,d,eta))
    for f,ph,d,link,window in itertools.product((.25,.375),(0,1.5*math.pi),(0,math.pi/2,math.pi),(-.25,.25),(False,True)):
        a.append(mk("linked",f,ph,d,.5,.5,link,window))
    assert OLD in a
    return a
def batch(m,L,T,omega,cs):
    err,target,driver=m;M,w=err.shape;dt=T/L;t=(np.arange(L)+.5)/L
    freq=np.interp(t,GRID,omega);theta=np.cumsum(freq*dt)-.5*freq*dt
    base=dt*(1-t);gam=dt*t;B=[];G=[]
    for c in cs:
        q=c["f"]*theta+c["phi"]
        # Explicit independent relative phase: phi2 = 2*phi1 + delta.
        u=(1-c["eta"])*np.cos(q)+c["eta"]*np.cos(2*q+c["delta"])
        b=base*(1+c["depth"]*u);B.append(b*base.sum()/b.sum())
        g=np.broadcast_to(gam[:,None],(L,w)).copy()
        if c["link"]:
            if c["window"]:
                j=np.arange(w)[None,:];center=t[:,None]*(w-1)
                env=.35+.65*np.exp(-.5*((j-center)/max(1,w/4))**2)
                v=env*np.sin(q[:,None]+math.pi*j/max(1,w-1))
            else:v=np.sin(q)[:,None]
            g*=1+c["link"]*v
            g*=gam.sum()/g.sum(axis=0)
        G.append(g)
    B=np.array(B);G=np.array(G)
    a=np.ones((len(cs),M),complex)/math.sqrt(M)
    for j in range(L):
        a*=np.exp(-1j*(G[:,j,:]@err.T))
        a=fwht(fwht(a)*np.exp(-1j*B[:,j,None]*driver[None,:]))
    assert np.max(abs(np.sum(abs(a)**2,axis=1)-1))<1e-8
    return np.sum(abs(a[:,target])**2,axis=1)
def main():
    begin=time.monotonic();check_driver()
    o=np.median([spectral(w,N,2,model(w,N,2))[1] for w,N in TRAIN],axis=0)
    cs=configs();dev=[build(w,N) for w,N in DEV];R=np.array([resources(w,N) for w,N in DEV],dtype=float)
    winners={};costbest={}
    for L,T in BUDGETS:
        P=np.stack([batch(m,L,T,o,cs) for m in dev]);means=P.mean(axis=0)
        ratio=np.mean(((L*R[:,0]+R[:,1])/R[:,2])[:,None]/np.maximum(P,1e-12),axis=0)
        for i,c in enumerate(cs):emit(kind="dev_grid",passes=L,total_time=T,config=c,mean_success=float(means[i]),relative_cost=float(ratio[i]))
        for fam in ("single","locked","linked","linear"):
            choices=[j for j,c in enumerate(cs) if c["family"]==fam]
            i=max(choices,key=lambda j:means[j]);key=(L,fam)
            if key not in winners or means[i]>winners[key][2]:winners[key]=(T,cs[i],float(means[i]),float(ratio[i]))
            i=min(choices,key=lambda j:ratio[j])
            if fam not in costbest or ratio[i]<costbest[fam][3]:costbest[fam]=(L,T,cs[i],float(ratio[i]))
    frozen=[dict(passes=L,family=f,T=v[0],config=v[1],dev_mean=v[2],dev_relative_cost=v[3]) for (L,f),v in sorted(winners.items())]
    emit(kind="frozen",development=DEV,selected=frozen,costbest=costbest,selection_complete_before_new_cases=True)
    hold=new_holdout();emit(kind="new_holdout",cases=hold)
    for w,N in hold:
        m=build(w,N);phase,read,grover=resources(w,N)
        for L in sorted(set(a for a,b in winners)):
            fams=("single","locked","linked","linear");choices={f:winners[(L,f)] for f in fams}
            family=max(("locked","linked"),key=lambda f:choices[f][2]);mt=choices[family]
            runs=[(f,v[0],v[1]) for f,v in choices.items()]
            runs += [("selected_harmonic",mt[0],mt[1]),("old_dual_same_time",mt[0],OLD),
                     ("single_same_time",mt[0],choices["single"][1]),("linear_same_time",mt[0],LIN)]
            for name,T,c in runs:
                p=float(batch(m,L,T,o,[c])[0]);cx=L*phase+read
                emit(kind="holdout_result",N=N,width=w,mode=name,passes=L,total_time=T,config=c,
                     success=p,cx_proxy=cx,expected_cx=cx/max(p,1e-12),grover_proxy=grover)
        for name,(L,T,c,_) in costbest.items():
            p=float(batch(m,L,T,o,[c])[0]);cx=L*phase+read
            emit(kind="cost_frozen",N=N,width=w,mode=name,passes=L,total_time=T,config=c,
                 success=p,cx_proxy=cx,expected_cx=cx/max(p,1e-12),grover_proxy=grover)
        # Test the exact old 32-pass winning pair at fixed duration,
        # and separately refine the newly selected 32-pass harmonic.
        fam=max(("locked","linked"),key=lambda f:winners[(32,f)][2]);T,c,*_=winners[(32,fam)]
        assert T==16.
        for L in (32,64,128):
            for name,k in (("old_dual",OLD),("new_harmonic",c),("single",winners[(32,"single")][1]),("linear",LIN)):
                p=float(batch(m,L,T,o,[k])[0])
                emit(kind="refinement",N=N,width=w,mode=name,passes=L,total_time=T,success=p)
    emit(kind="summary",elapsed=time.monotonic()-begin,dev=len(DEV),new_holdout=len(hold),
         configurations=len(cs),budgets=len(BUDGETS),simulation_only=True,no_instance_spectral_calibration=True)
if __name__=="__main__":main()
