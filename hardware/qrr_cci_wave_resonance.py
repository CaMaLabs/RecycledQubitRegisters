"""CCI-Wave resonance / phase-cycling audit.
Overlapping moving carry windows, soft retained penalties, and simple global
or local mixers. No hard predicate locking or recursive preparation.
Fixed parameter grid, no solution-specific optimization. Exact toy simulator.
Also verify a reusable phase-gradient register on small quantum circuits.
"""
import argparse,math,itertools,functools,time,json
import numpy as np
from qiskit import QuantumCircuit
import qrr_cci_lookup_free_carry_lift as lift
import qrr_cci_wave_mixer as wave
from qrr_cci_sparse_verify import sparse

def emit(**x):print(json.dumps(x,default=str),flush=True)
def gradient_add(q,ctrl,grad,constant):
    # Controlled modular addition of a classical constant to a phase
    # gradient eigenstate. Each set bit is a controlled increment.
    for j in range(len(grad)):
        if not constant>>j&1:continue
        for k in reversed(range(j+1,len(grad))):
            controls=[ctrl]+grad[j:k]
            if len(controls)==2:q.ccx(*controls,grad[k])
            else:q.mcx(controls,grad[k])
        q.cx(ctrl,grad[j])
def gradient_stream(w,N,active,angles,g):
    U,_,(p,qq,a,scratch,helper,n)=lift.lift(w,N,active)
    z=QuantumCircuit(n+g);z.compose(U,range(n),inplace=True);grad=list(range(n,n+g))
    for j,C in enumerate(angles,w):
        b=a[j]
        if N>>j&1:z.x(b)
        gradient_add(z,b,grad,C%(1<<g))
        if N>>j&1:z.x(b)
    z.compose(U.inverse(),range(n),inplace=True)
    return z
def gradient_test(w,N):
    if w>6:return
    # Two different phase sweeps, with an intervening mixer, reuse exactly
    # the same phase-gradient register without measuring or reinitializing it.
    g=4;G=1<<g;active=w
    constants=[[1+(j%3) for j in range(w)], [2+((j+1)%3) for j in range(w)]]
    D=[wave.phase_stream(w,N,active,[2*math.pi*C/G for C in cs]) for cs in constants]
    S=[gradient_stream(w,N,active,cs,g) for cs in constants]
    n=D[0].num_qubits;q=QuantumCircuit(n);z=QuantumCircuit(n+g)
    for a in (q,z):a.x([0,w-1]);a.h(range(1,w-1))
    for j in range(g):z.h(n+j);z.p(2*math.pi*(1<<j)/G,n+j)
    q.compose(D[0],inplace=True);z.compose(S[0],inplace=True)
    q.rx(.37,1);z.rx(.37,1)
    q.compose(D[1],inplace=True);z.compose(S[1],inplace=True)
    direct,_,_=sparse(q);actual,_,_=sparse(z)
    expected={x|(k<<n):amp*np.exp(2j*math.pi*k/G)/math.sqrt(G) for x,amp in direct.items() for k in range(G)}
    overlap=sum(np.conj(a)*actual.get(x,0) for x,a in expected.items())
    error=max(abs(actual.get(x,0)-overlap/abs(overlap)*expected.get(x,0)) for x in set(actual)|set(expected))
    assert abs(abs(overlap)-1)<1e-8 and error<1e-8
    emit(kind="gradient_reuse",N=N,width=w,gradient_bits=g,sweeps=2,overlap=float(abs(overlap)),
         max_amplitude_error=float(error),gradient_returned_unchanged=True,
         direct_cost=lift.counts(D[0]),gradient_cost=lift.counts(S[0]),
         note="direct arbitrary-phase and gradient integer-add costs are not equal fault-tolerant T costs")
def uniform_reflection(w,beta):
    r=w-2;z=QuantumCircuit(w+r-1);bits=list(range(1,w-1));scratch=list(range(w,w+r-1))
    z.h(bits);z.x(bits)
    if r==1:z.p(2*beta,bits[0])
    else:
        z.ccx(bits[0],bits[1],scratch[0])
        for j in range(2,r):z.ccx(scratch[j-2],bits[j],scratch[j-1])
        z.p(2*beta,scratch[r-2])
        for j in reversed(range(2,r)):z.ccx(scratch[j-2],bits[j],scratch[j-1])
        z.ccx(bits[0],bits[1],scratch[0])
    z.x(bits);z.h(bits);return z
def weights(rule,t,w):
    j=np.arange(w,dtype=float)
    if rule=="flat":return np.ones(w)
    if rule=="overlap":
        # Forward overlapping windows, with a smooth retained floor.
        c=t*(w-1);sigma=max(1.,w/5.)
        front=np.clip((c+2*sigma-j)/(2*sigma),0,1)
        return front*(.35+.65*np.exp(-.5*((j-c)/sigma)**2))+t*t*.35
    if rule=="revisit":
        # Revisit constraints twice; late floor gradually restores all bits.
        c=(w-1)*(.5-.5*math.cos(4*math.pi*t));sigma=max(1.,w/4.)
        return t*t+(1-t*t)*np.exp(-.5*((j-c)/sigma)**2)
    if rule=="chirp":
        # Soft front moving monotonically; never prohibit old transitions.
        c=t*(w+2)-1;return 1/(1+np.exp((j-c)/max(.7,w/10.)))
    raise ValueError(rule)
def audit(w,N):
    t0=time.monotonic();r=w-2;M=1<<r;words=np.arange(M)
    # Only the logical simulator enumerates states; the phase circuit
    # itself is synthesized by reversible arithmetic, not a truth table.
    mismatch=np.array([wave.diag(N,w,int(x)) for x in words])
    target=np.all(mismatch==0,axis=1);assert target.sum()==2
    gradient_test(w,N)
    arithmetic=lift.counts(wave.phase_stream(w,N,w,[.193+.003*j for j in range(w)]))
    read=lift.counts(lift.clean_readout(w,N));global_cost=lift.counts(uniform_reflection(w,.193))
    xcost={k:lift.counts(wave.mixer(w,N,0,(1<<k)-1,.193)) for k in (1,2,3) if k<=r}
    def run(rule,driver,layers,total):
        a=np.ones(M,dtype=complex)/math.sqrt(M);dt=total/layers
        # Predeclared local moves; independent of the instance.
        radius=2 if driver=="x2" else 1
        masks=[sum(1<<j for j in c) for s in range(1,radius+1) for c in itertools.combinations(range(r),s)]
        use_local=driver in ("x1","x2","hybrid");use_global=driver in ("global","hybrid")
        phase_weight=[];check=[]
        for j in range(layers):
            x=(j+.5)/layers;gamma=dt*x;beta=dt*(1-x)
            wt=weights(rule,x,w)
            a*=np.exp(-1j*gamma*(mismatch@wt))
            if use_local:
                b=beta*r/len(masks)*(0.5 if driver=="hybrid" else 1.)
                for mask in masks:a=np.cos(b)*a+1j*np.sin(b)*a[words^mask]
            if use_global:
                b=beta*(.5 if driver=="hybrid" else 1.)
                # Uniform reflection needs no prefix-state reconstruction.
                # Scale with r to compare driver spectral scale to local X.
                a+=(np.exp(2j*b*r)-1)*np.mean(a)
            assert abs(np.vdot(a,a).real-1)<1e-8
            if (j+1)%max(1,layers//4)==0:
                check.append(dict(layer=j+1,success=float(np.sum(abs(a[target])**2)),
                    mean_carry_error=float(np.sum(abs(a)**2*mismatch.sum(axis=1)))))
        dc=0;dtf=0;depth=0
        if use_global:dc+=global_cost["cx"];dtf+=global_cost["ccx"];depth+=global_cost["depth"]
        if use_local:
            for m in masks:
                u=xcost[m.bit_count()];dc+=u["cx"];dtf+=u["ccx"];depth+=u["depth"]
        proxy=layers*(arithmetic["cx"]+dc+6*(arithmetic["ccx"]+dtf))+read["cx_6_per_toffoli"]
        return dict(success=float(np.sum(abs(a[target])**2)),cx_proxy=proxy,
                    component_depth=layers*(arithmetic["depth"]+depth)+read["depth"],
                    checkpoints=check,oracle_passes=layers)
    for rule in ("flat","overlap","revisit","chirp"):
        for driver in ("x1","x2","global","hybrid"):
            for layers,total in ((8,4.),(16,8.),(32,16.),(64,32.)):
                emit(kind="resonant_wave",N=N,width=w,rule=rule,driver=driver,layers=layers,total=total,simulator_only=True,
                    **run(rule,driver,layers,total))
    emit(kind="summary",N=N,width=w,elapsed=time.monotonic()-t0,phase_oracle=arithmetic,
        global_reflection=global_cost,readout=read,lookup_entries_in_synthesis=0)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--width",type=int,required=True);p.add_argument("--N",type=int,required=True);a=p.parse_args();audit(a.width,a.N)
