"""CCI-Wave subharmonic frequency, phase offset, and pass-budget audit.

The previous holdouts become development data. A fixed configuration per
arithmetic-pass budget is selected using those instances, then evaluated
on entirely new generated semiprimes. No new-instance spectrum or fitting.
Walsh-Hadamard simulation exactly implements commuting one/two-bit drives.
Equal-time timestep refinement separates frequency effects from discretization.
"""
import math,random,itertools,time,json
import numpy as np
import qrr_cci_wave_mixer as wave
import qrr_cci_lookup_free_carry_lift as lift
from qrr_cci_wave_resonance import uniform_reflection
from qrr_cci_wave_spectral_matching import TRAIN,HOLDOUT,GRID,model,spectral
DEV=HOLDOUT
BUDGETS=[(8,4.),(8,8.),(8,12.),(12,6.),(12,12.),(16,8.),(16,12.),(16,16.),(24,12.),(24,16.),(32,16.),(32,24.)]
def emit(**x):print(json.dumps(x,default=str),flush=True)
def prime(n):return n>1 and all(n%d for d in range(2,math.isqrt(n)+1))
def new_cases():
    rng=random.Random(20261227);used={n for _,n in TRAIN+HOLDOUT};out=[]
    for w in (8,9,10,11,12):
        ps=[x for x in range((1<<(w-1))+1,1<<w,2) if prime(x)]
        while sum(a==w for a,b in out)<3:
            p,q=rng.sample(ps,2);N=p*q
            if N not in used:used.add(N);out.append((w,N))
    return out
def fwht(a):
    x=a.copy();n=x.shape[-1];h=1
    while h<n:
        y=x.reshape(-1,n//(2*h),2,h)
        l=y[:,:,0,:].copy();r=y[:,:,1,:].copy()
        y[:,:,0,:]=l+r;y[:,:,1,:]=l-r;h*=2
    return x/math.sqrt(n)
def spectrum_driver(r):
    # X and XX translation eigenvalues after a Walsh transform.
    z=np.array([r-2*i.bit_count() for i in range(1<<r)],dtype=float)
    return -(r/(r+r*(r-1)/2))*(z+(z*z-r)/2)
def check_driver():
    rng=np.random.default_rng(116)
    for r in (3,4,6):
        x=np.arange(1<<r);a=rng.normal(size=len(x))+1j*rng.normal(size=len(x));a/=np.linalg.norm(a)
        b=a.copy();beta=.241
        masks=[sum(1<<j for j in c) for k in (1,2) for c in itertools.combinations(range(r),k)]
        for mask in masks:
            t=beta*r/len(masks);b=np.cos(t)*b+1j*np.sin(t)*b[x^mask]
        v=fwht(fwht(a[None,:])*np.exp(-1j*beta*spectrum_driver(r))[None,:])[0]
        assert np.max(abs(v-b))<1e-10
def cfgs():
    out=[("linear",0.,0.,0.),("early",0.,0.,.35),("late",0.,0.,.35)]
    out += [("res",f,off,amp) for f in (.25,.375,.5,.625,.75,.875,1.0)
            for off in (0.,math.pi/2,math.pi,3*math.pi/2) for amp in (.2,.35,.5)]
    return out
def build(w,N):
    r=w-2;M=1<<r;cost=np.array([sum(wave.diag(N,w,x)) for x in range(M)],dtype=float)
    assert (cost==0).sum()==2
    return cost,spectrum_driver(r)
def batch(model,steps,T,omega,configs):
    cost,driver=model;M=len(cost);timegrid=(np.arange(steps)+.5)/steps;dt=T/steps
    freq=np.interp(timegrid,GRID,omega);theta=np.cumsum(freq*dt)-.5*freq*dt
    base=dt*(1-timegrid);bet=[]
    for typ,f,offset,amp in configs:
        if typ=="res":b=base*(1+amp*np.cos(f*theta+offset))
        elif typ=="early":b=base*(1+amp*(1-2*timegrid))
        elif typ=="late":b=base*(1+amp*(2*timegrid-1))
        else:b=base
        bet.append(b*(base.sum()/b.sum()))
    bet=np.array(bet);a=np.ones((len(configs),M),complex)/math.sqrt(M)
    for j in range(steps):
        a*=np.exp(-1j*dt*timegrid[j]*cost)[None,:]
        a=fwht(fwht(a)*np.exp(-1j*bet[:,j,None]*driver[None,:]))
    assert np.max(abs(np.sum(abs(a)**2,axis=1)-1))<1e-8
    return np.sum(abs(a[:,cost==0])**2,axis=1)
def resources(w,N):
    r=w-2
    phase=lift.counts(wave.phase_stream(w,N,w,[.21]*w))["cx_6_per_toffoli"]
    read=lift.counts(lift.clean_readout(w,N))["cx_6_per_toffoli"]
    g_or=lift.counts(lift.phase_oracle(w,N,w))["cx_6_per_toffoli"]
    g_m=lift.counts(uniform_reflection(w,.37))["cx_6_per_toffoli"]
    G=max(1,math.ceil(math.pi/(4*math.asin(math.sqrt(2/(1<<r))))-.5-1e-12))
    return phase+r*(r-1),read,G*(g_or+g_m)+read
def main():
    begin=time.monotonic();check_driver()
    # Reuse exactly the preceding frozen spectral training profile.
    o=np.median([spectral(w,N,2,model(w,N,2))[1] for w,N in TRAIN],axis=0)
    configs=cfgs();devmodels=[build(w,N) for w,N in DEV]
    R=np.array([resources(w,N) for w,N in DEV],dtype=float)
    winners={};linear={};global_best=None
    for L,T in BUDGETS:
        P=np.stack([batch(m,L,T,o,configs) for m in devmodels])
        mean=P.mean(axis=0);ratio=np.mean(((L*R[:,0]+R[:,1])/R[:,2])[:,None]/np.maximum(P,1e-12),axis=0)
        for i,k in enumerate(configs):
            emit(kind="development_grid",passes=L,total_time=T,config=k,mean_success=float(mean[i]),mean_relative_expected_cx=float(ratio[i]))
        # Pick one winner per pass budget by development mean recovery
        # and one linear control with the same allowed time grid.
        i=int(np.argmax(mean[3:]))+3
        if L not in winners or mean[i]>winners[L][2]:winners[L]=(T,configs[i],float(mean[i]))
        if L not in linear or mean[0]>linear[L][1]:linear[L]=(T,float(mean[0]))
        i=int(np.argmin(ratio))
        if global_best is None or ratio[i]<global_best[3]:global_best=(L,T,configs[i],float(ratio[i]))
    emit(kind="frozen",winners=winners,linear_controls=linear,lowest_development_cost=global_best,
         development=DEV,frequency_profile=o.tolist(),selection_complete_before_new_cases=True)
    hold=new_cases();emit(kind="new_holdout",cases=hold)
    for w,N in hold:
        m=build(w,N);phase,read,grover=resources(w,N)
        for L,(T,k,_) in sorted(winners.items()):
            # Same time and pass count, optimized linear control with
            # independent development-only time choice, and fixed
            # original half-frequency pulse at matching time.
            cases=[("selected",T,k),("linear_same_time",T,configs[0]),
                   ("linear_dev_best",linear[L][0],configs[0]),
                   ("half_frequency",T,("res",.5,0.,.35)),
                   ("matched_frequency",T,("res",1.,0.,.35)),
                   ("early_envelope",T,configs[1]),("late_envelope",T,configs[2])]
            for name,t,c in cases:
                p=float(batch(m,L,t,o,[c])[0]);cx=L*phase+read
                emit(kind="holdout_result",N=N,width=w,mode=name,passes=L,total_time=t,config=c,success=p,
                     cx_proxy=cx,expected_cx=cx/max(p,1e-12),grover_proxy=grover)
        L,T,c,_=global_best
        p=float(batch(m,L,T,o,[c])[0]);cx=L*phase+read
        emit(kind="holdout_global_cost",N=N,width=w,passes=L,total_time=T,config=c,
             success=p,cx_proxy=cx,expected_cx=cx/max(p,1e-12),grover_proxy=grover)
        # Fixed physical evolution time; refine Trotter step size.
        T,c,_=winners[32]
        for L in (32,64,128):
            for name,k in (("selected",c),("linear",configs[0]),("half_frequency",("res",.5,0.,.35))):
                p=float(batch(m,L,T,o,[k])[0]);emit(kind="refinement",N=N,width=w,mode=name,
                    passes=L,total_time=T,success=p)
    emit(kind="summary",elapsed=time.monotonic()-begin,development_count=len(DEV),new_holdout_count=len(hold),
         configurations=len(configs),budgets=len(BUDGETS),simulation_only=True)
if __name__=="__main__":main()
