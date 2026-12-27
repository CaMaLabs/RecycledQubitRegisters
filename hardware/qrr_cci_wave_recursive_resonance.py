"""Recursive CCI-Wave multi-tone reinforcement audit.
Use the earlier frozen spectral profile, multiple bounded modulation tones,
and soft overlapping carry phase windows. No per-instance spectral learning
on the new holdout. Single-tone controls get the same development search,
time grid, integrated driver strength and arithmetic pass budgets.
"""
import math,random,itertools,time,json
import numpy as np
import qrr_cci_wave_mixer as wave
from qrr_cci_wave_subharmonic import TRAIN,HOLDOUT,GRID,model,spectral,fwht,spectrum_driver,resources,prime,new_cases,check_driver
DEV=new_cases()
BUDGETS=[(8,4.),(8,8.),(12,8.),(12,12.),(16,8.),(16,12.),(16,16.),(24,12.),(24,16.),(32,16.)]
def emit(**x):print(json.dumps(x,default=str),flush=True)
def new_holdout():
    rng=random.Random(20261228);used={n for _,n in TRAIN+HOLDOUT+DEV};out=[]
    for w in (8,9,10,11,12,13):
        ps=[x for x in range((1<<(w-1))+1,1<<w,2) if prime(x)]
        while sum(a==w for a,b in out)<3:
            p,q=rng.sample(ps,2);N=p*q
            if N not in used:used.add(N);out.append((w,N))
    return out
def make(family,tones,phase,delta,depth,env,carry):
    return dict(family=family,tones=list(tones),phase=phase,delta=delta,depth=depth,env=env,carry=carry)
def configs():
    a=[make("linear",[],0,0,0,"flat",0)]
    for f,ph,amp in itertools.product((.25,.375,.5,.625,.75,1.),(0,1.5*math.pi),(.35,.5)):
        a.append(make("single",[f],ph,0,amp,"flat",0))
    for pair,ph,d,env in itertools.product(((.25,.5),(.375,.5),(.375,.75),(.5,1.),(.25,.375)),
            (0,1.5*math.pi),(0,math.pi/2,math.pi,1.5*math.pi),("flat","retain")):
        a.append(make("dual",pair,ph,d,.5,env,0))
    for fs,ph,d in itertools.product(((.25,.375,.5),(.375,.5,.75),(.25,.5,1.)),(0,1.5*math.pi),(0,math.pi/2)):
        a.append(make("triple",fs,ph,d,.5,"retain",0))
    for fs,ph,d,carry in itertools.product(((.375,),(.5,),(.375,.5),(.375,.5,.75)),
            (0,1.5*math.pi),(0,math.pi/2),(-.2,.2)):
        a.append(make("carry_coupled",fs,ph,d,.5,"retain",carry))
    for carry in (-.2,.2):
        a.append(make("carry_only",[],0,0,0,"flat",carry))
    return a
def build(w,N):
    r=w-2;M=1<<r
    error=np.array([wave.diag(N,w,x) for x in range(M)],dtype=float)
    targets=(error.sum(axis=1)==0);assert targets.sum()==2
    return error,targets,spectrum_driver(r)
def batch(m,L,T,omega,cs):
    err,target,driver=m;M,w=err.shape;dt=T/L;t=(np.arange(L)+.5)/L
    freq=np.interp(t,GRID,omega);theta=np.cumsum(freq*dt)-.5*freq*dt
    base=dt*(1-t);gam=dt*t;B=[];G=[]
    for c in cs:
        fs=c["tones"];u=np.zeros(L)
        # Earlier tones persist while later tones enter. Normalized
        # envelopes never hard-lock or exceed the common depth limit.
        if fs:
            if c["env"]=="retain" and len(fs)>1:
                weights=np.stack([np.ones(L)]+[np.clip(t*2-(j-1)*.55,0,1) for j in range(1,len(fs))])
                weights/=weights.sum(axis=0)
            else:weights=np.ones((len(fs),L))/len(fs)
            for k,f in enumerate(fs):
                u+=weights[k]*np.cos(f*theta+c["phase"]+k*c["delta"])
        b=base*(1+c["depth"]*u);B.append(b*base.sum()/b.sum())
        # Independent carry-window phase reinforcement: the pulse moves
        # across overlapping local windows, all bits retain a nonzero
        # penalty. Preserve the integrated rotation angle of every bit.
        g=np.broadcast_to(gam[:,None],(L,w)).copy()
        if c["carry"]:
            j=np.arange(w)[None,:];center=t[:,None]*(w-1)
            env=.35+.65*np.exp(-.5*((j-center)/max(1,w/4))**2)
            phase=.5*theta[:,None]+c["phase"]+math.pi*j/max(w-1,1)
            g*=1+c["carry"]*env*np.cos(phase)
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
    winners={}
    for L,T in BUDGETS:
        P=np.stack([batch(m,L,T,o,cs) for m in dev])
        means=P.mean(axis=0);ratio=np.mean(((L*R[:,0]+R[:,1])/R[:,2])[:,None]/np.maximum(P,1e-12),axis=0)
        for i,c in enumerate(cs):
            emit(kind="dev_grid",passes=L,total_time=T,config=c,mean_success=float(means[i]),relative_cost=float(ratio[i]))
        for fam in ("single","dual","triple","carry_coupled","carry_only","linear"):
            choices=[j for j,c in enumerate(cs) if c["family"]==fam]
            i=max(choices,key=lambda j:means[j]);key=(L,fam)
            if key not in winners or means[i]>winners[key][2]:winners[key]=(T,cs[i],float(means[i]),float(ratio[i]))
    frozen=[dict(passes=L,family=f,T=v[0],config=v[1],dev_mean=v[2],dev_relative_cost=v[3]) for (L,f),v in sorted(winners.items())]
    emit(kind="frozen",development=DEV,selected=frozen,selection_complete_before_new_cases=True)
    hold=new_holdout();emit(kind="new_holdout",cases=hold)
    for w,N in hold:
        m=build(w,N);phase,read,grover=resources(w,N)
        for L in sorted(set(a for a,b in winners)):
            fams=("single","dual","triple","carry_coupled","carry_only","linear")
            choices={f:winners[(L,f)] for f in fams}
            # Choose the best interacting-tone/carry arm from development
            # only; include all families and same-duration single control.
            family=max(("dual","triple","carry_coupled"),key=lambda f:choices[f][2])
            mt=choices[family]
            runs=[(f,v[0],v[1]) for f,v in choices.items()]
            runs.append(("selected_multi",mt[0],mt[1]))
            runs.append(("single_same_time",mt[0],choices["single"][1]))
            runs.append(("linear_same_time",mt[0],choices["linear"][1]))
            for name,T,c in runs:
                p=float(batch(m,L,T,o,[c])[0]);cx=L*phase+read
                emit(kind="holdout_result",N=N,width=w,mode=name,passes=L,total_time=T,config=c,
                     success=p,cx_proxy=cx,expected_cx=cx/max(p,1e-12),grover_proxy=grover)
        # Convergence audit at equal time and fixed development choice.
        L=16;f=max(("dual","triple","carry_coupled"),key=lambda k:winners[(L,k)][2])
        T,c,*_=winners[(L,f)]
        for n in (16,32,64):
            for name,k in (("multi",c),("single",winners[(16,"single")][1]),("linear",winners[(16,"linear")][1])):
                p=float(batch(m,n,T,o,[k])[0]);emit(kind="refinement",N=N,width=w,mode=name,passes=n,total_time=T,success=p)
    emit(kind="summary",elapsed=time.monotonic()-begin,dev=len(DEV),new_holdout=len(hold),configurations=len(cs),
         budgets=len(BUDGETS),simulator_only=True,no_instance_spectral_calibration=True)
if __name__=="__main__":main()
