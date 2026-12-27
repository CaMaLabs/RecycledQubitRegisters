"""CCI-Wave spectral matching benchmark.
Diagonalize the small logical carry Hamiltonians for diagnostics only.
Freeze a spectral schedule learned from a declared training set, then
test it on separate instances without using their spectra in that arm.
Compare matched/detuned drive modulation and local-adiabatic schedules
at identical arithmetic pass counts. Full-instance spectrum arms are
diagnostic and not claimed scalable. No factor-specific phase fitting.
"""
import math,itertools,json,time
import numpy as np
import qrr_cci_lookup_free_carry_lift as lift
import qrr_cci_wave_mixer as wave
from qrr_cci_wave_resonance import uniform_reflection
TRAIN=[(5,899),(6,1591),(6,2491),(8,40301)]
HOLDOUT=[(8,46127),(8,33227),(8,17947),(9,250997),(9,122821),(10,1022117),(10,706777),(10,527707)]
GRID=np.linspace(.025,.975,39)
def emit(**x):print(json.dumps(x,default=str),flush=True)
def model(w,N,radius):
    r=w-2;M=1<<r;xs=np.arange(M)
    errors=np.array([wave.diag(N,w,int(x)) for x in xs]);cost=errors.sum(axis=1).astype(float)
    assert np.count_nonzero(cost==0)==2
    masks=[sum(1<<j for j in c) for k in range(1,radius+1) for c in itertools.combinations(range(r),k)]
    D=np.zeros((M,M))
    for mask in masks:D[xs,xs^mask]-=r/len(masks)
    return xs,cost,masks,D
def spectral(w,N,radius,model):
    xs,cost,masks,D=model;C=np.diag(cost);dH=C-D
    density=[];omega=[];gaps=[];coupled_gaps=[]
    for s in GRID:
        E,V=np.linalg.eigh((1-s)*D+s*C)
        g=E[1:]-E[0];assert np.min(g)>=-1e-9
        coupl=abs(V[:,1:].T@dH@V[:,0])
        floor=np.maximum(g,1e-4)
        weight=(coupl/floor**2)**2
        density.append(float(np.sqrt(weight.sum())))
        # Dominant transition for a modulation of the driver's amplitude:
        # use actual driver matrix elements, rather than an arbitrary wave.
        drive=abs(V[:,1:].T@D@V[:,0])
        score=(drive/floor)**2
        index=int(np.argmax(score));omega.append(float(g[index]))
        gaps.append(float(g[0]));coupled_gaps.append(float(g[index]))
    raw=np.array(density);scale=max(float(np.median(raw)),1e-9)
    # Clip singular slowdowns due to nearly degenerate ground states.
    # Normalization prevents the training set from over-weighting one case.
    d=np.clip(raw/scale,.2,12.)
    d/=np.mean(d)
    emit(kind="spectrum",N=N,width=w,radius=radius,training=(w,N) in TRAIN,
         s=GRID.tolist(),gap=gaps,dominant_drive_frequency=omega,
         nonadiabatic_weight=d.tolist(),minimum_gap=min(gaps),
         classical_dense_diagonalization=True)
    return d,np.array(omega)
def schedule(layers,density=None):
    t=(np.arange(layers)+.5)/layers
    if density is None:return t
    # Invert integrated density to spend more time at bottlenecks.
    x=np.r_[0.,GRID,1.];v=np.r_[density[0],density,density[-1]]
    c=np.r_[0.,np.cumsum((v[:-1]+v[1:])*np.diff(x)/2)];c/=c[-1]
    return np.interp(t,c,x)
def simulate(model,w,steps,total,ss,omega=None,detuning=1.):
    xs,cost,masks,D=model;r=w-2;M=len(xs);dt=total/steps
    a=np.ones(M,dtype=complex)/math.sqrt(M);betas=dt*(1-ss)
    if omega is not None:
        freq=np.interp(ss,GRID,omega);angle=np.cumsum(freq*dt)-.5*freq*dt
        b=betas*(1+.35*np.cos(detuning*angle))
        # Match the total integrated driver angle, not just pass counts.
        betas=b*(betas.sum()/b.sum())
    for j in range(steps):
        a*=np.exp(-1j*dt*ss[j]*cost)
        b=betas[j]*r/len(masks)
        for mask in masks:a=math.cos(b)*a+1j*math.sin(b)*a[xs^mask]
        assert abs(np.vdot(a,a).real-1)<1e-8
    return float(np.sum(abs(a[cost==0])**2))
def main():
    begin=time.monotonic();models={};spectra={};frozen={}
    # Fit only the declared training set before running any holdout arm.
    for radius in (1,2):
        for w,N in TRAIN:
            m=model(w,N,radius);models[w,N,radius]=m
            spectra[w,N,radius]=spectral(w,N,radius,m)
        d=np.median([spectra[w,N,radius][0] for w,N in TRAIN],axis=0)
        o=np.median([spectra[w,N,radius][1] for w,N in TRAIN],axis=0)
        frozen[radius]=(d,o)
        emit(kind="frozen_schedule",radius=radius,training=TRAIN,s=GRID.tolist(),
             density=d.tolist(),frequency=o.tolist())
    # Full-instance spectral results are calculated for diagnostic arms
    # only; transferable arms consume frozen training profiles.
    for w,N in TRAIN+HOLDOUT:
        phase=lift.counts(wave.phase_stream(w,N,w,[.21]*w))
        read=lift.counts(lift.clean_readout(w,N))
        g_oracle=lift.counts(lift.phase_oracle(w,N,w))
        g_mix=lift.counts(uniform_reflection(w,.37))
        g_rounds=max(1,math.ceil(math.pi/(4*math.asin(math.sqrt(2/(1<<(w-2)))))-.5-1e-12))
        g_cost=g_rounds*(g_oracle["cx_6_per_toffoli"]+g_mix["cx_6_per_toffoli"])+read["cx_6_per_toffoli"]
        emit(kind="matched_grover_proxy",N=N,width=w,rounds=g_rounds,cx_proxy=g_cost,
             ideal_success=1.,known_two_solution_calibration=True)
        for radius in (1,2):
            key=w,N,radius
            if key not in models:
                models[key]=model(w,N,radius);spectra[key]=spectral(w,N,radius,models[key])
            m=models[key];d,o=frozen[radius];di,oi=spectra[key]
            driver_cx=sum(2*(int(mask).bit_count()-1) for mask in m[2])
            for steps,total in ((8,4.),(16,8.),(32,16.),(64,32.)):
                x=schedule(steps)
                cases=[
                    ("linear",x,None,1.,False),
                    ("smooth",.5-.5*np.cos(math.pi*x),None,1.,False),
                    ("trained_slow",schedule(steps,d),None,1.,False),
                    ("trained_reversed",schedule(steps,d[::-1]),None,1.,False),
                    ("trained_matched",x,o,1.,False),
                    ("trained_detuned_half",x,o,.5,False),
                    ("trained_detuned_double",x,o,2.,False),
                    ("trained_slow_matched",schedule(steps,d),o,1.,False),
                    ("instance_slow_diagnostic",schedule(steps,di),None,1.,True),
                    ("instance_matched_diagnostic",x,oi,1.,True)]
                for name,ss,frequency,detuning,diagnostic in cases:
                    p=simulate(m,w,steps,total,ss,frequency,detuning)
                    cx=steps*(phase["cx_6_per_toffoli"]+driver_cx)+read["cx_6_per_toffoli"]
                    emit(kind="spectral_result",N=N,width=w,radius=radius,split="train" if (w,N) in TRAIN else "holdout",
                        mode=name,passes=steps,total_time=total,success=p,cx_proxy=cx,
                        cx_per_success=cx/p if p else None,full_instance_spectrum_used=diagnostic,
                        fixed_training_profile=name.startswith("trained"))
    emit(kind="summary",training=TRAIN,holdout=HOLDOUT,elapsed=time.monotonic()-begin,
         physical_resonance_claim=False,full_instance_spectrum_scalable=False)
if __name__=="__main__":main()
