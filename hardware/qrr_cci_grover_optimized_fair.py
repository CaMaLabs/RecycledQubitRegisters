"""Matched-domain CCI versus Grover; actual Fez, no postselection.
Symbolic ANF compilation is charged and explicitly not a scalable oracle claim.
"""
import os,json,math,random,time
from pathlib import Path
from datetime import datetime,timezone
from qiskit import QuantumCircuit,qpy
from qiskit.quantum_info import Statevector
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission
from qrr_hardware_provenance import snapshot,attach,sha256
from qrr_cci_topology_carry_reuse import prep,polys,decode,native_stats
from qrr_cci_stateprep_global_witness import product,mul
OUT=Path('results/real_qpu/cci_grover_optimized_fair')
CASES=[(21,3),(91,4),(143,4)]
SHOTS=256;CAP=30;TWO_CAP=120;DEPTH_CAP=340

def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')
def oracle(N,w,projected):
    m=w-2
    p=[{0}]+[{1<<i} for i in range(m)]+[{0}]+[set() for _ in range(w)]
    q=([{0}]+polys(N,w) if projected else [{0}]+[{1<<(m+i)} for i in range(w-1)])+[set() for _ in range(w)]
    pp=product(p,q);f={0}
    for k in range(2*w):
        f=mul(f,pp[k]^({0} if not (N>>k)&1 else set()))
    return f

def integer_poly(terms):
    f={}
    for m in sorted(terms):
        old=f.copy();f[m]=f.get(m,0)+1
        for k,v in old.items():f[k|m]=f.get(k|m,0)-2*v
    return {k:v for k,v in f.items() if v}

def monomial(c,mask,theta):
    t=math.remainder(theta,2*math.pi)
    if abs(t)<1e-10:return
    ix=[i for i in range(c.num_qubits) if mask>>i&1]
    if not ix:c.global_phase+=t
    elif len(ix)==1:c.p(t,ix[0])
    elif len(ix)==2:c.cp(t,*ix)
    else:c.mcp(t,ix[:-1],ix[-1])

def mark(c,f,theta):
    if abs(theta-math.pi)<1e-10:
        for mask in sorted(f):monomial(c,mask,theta)
    else:
        for mask,k in integer_poly(f).items():monomial(c,mask,theta*k)

def success(p,N,w):
    return float(sum(v for i,v in enumerate(p) if math.prod(decode(i,w))==N))
# All arms have access to identical exact diagonal synthesis methods.
from qiskit.circuit.library import RCCXGate
from qrr_cci_phase_boundary_reuse import phase_candidate, rcr_prep

def ctrl_phase(c,ix,theta,n,method):
    t=math.remainder(theta,2*math.pi)
    if abs(t)<1e-10:return
    if method!='relative' or len(ix)<3:
        monomial(c,sum(1<<i for i in ix),t);return
    # Clean-workspace phase gadget: compute a conjunction with relative
    # Toffolis, phase it, and exactly uncompute. Input-dependent phases cancel.
    stack=[]
    a=n
    c.append(RCCXGate(),[ix[0],ix[1],a]);stack.append([ix[0],ix[1],a])
    for bit in ix[2:-1]:
        nxt=a+1;c.append(RCCXGate(),[a,bit,nxt]);stack.append([a,bit,nxt]);a=nxt
    c.cp(t,a,ix[-1])
    for triple in reversed(stack):c.append(RCCXGate().inverse(),triple)

def truth(f,k):
    return [sum((x&mask)==mask for mask in f)%2 for x in range(1<<k)]

def cubes(f,k):
    # Exact disjoint Boolean cube cover; public arithmetic predicate only.
    # This is exponential classical specialization, not a scalable oracle.
    from itertools import product as cart
    vals=truth(f,k);candidates=[]
    for pattern in cart((-1,0,1),repeat=k):
        mask=sum(1<<i for i,v in enumerate(pattern) if v!=-1)
        bits=sum(1<<i for i,v in enumerate(pattern) if v==1)
        cover={x for x in range(1<<k) if x&mask==bits}
        if cover and all(vals[x] for x in cover):candidates.append((mask,bits,cover))
    left={x for x in range(1<<k) if vals[x]};out=[]
    while left:
        mask,bits,cover=min((a for a in candidates if a[2]<=left),key=lambda a:(-len(a[2]),a[0].bit_count(),a[0],a[1]))
        out.append((mask,bits));left-=cover
    return out

def parity_phase(c,vals,theta,k):
    # Exact Walsh parity expansion; synthesize parity networks using a
    # shared pivot. Correct all diagonal phases, including the constant.
    coeff=[sum(v*(-1 if (x&mask).bit_count()%2 else 1) for x,v in enumerate(vals))/(1<<k) for mask in range(1<<k)]
    c.global_phase+=theta*sum(coeff)
    for pivot in range(k):
        masks=[mask for mask in range(1,1<<k) if mask.bit_length()-1==pivot and abs(coeff[mask])>1e-12]
        current=0
        while masks:
            mask=min(masks,key=lambda a:((current^(a^(1<<pivot))).bit_count(),a))
            nxt=mask^(1<<pivot)
            for b in range(pivot):
                if (current^nxt)>>b&1:c.cx(b,pivot)
            c.p(-2*theta*coeff[mask],pivot);current=nxt;masks.remove(mask)
        for b in range(pivot):
            if current>>b&1:c.cx(b,pivot)

def optimized_mark(c,f,theta,n,k,method):
    if method=='anf':
        mark(c,f,theta)
    elif method=='parity':
        parity_phase(c,truth(f,k),theta,k)
    else:
        for mask,bits in cubes(f,k):
            ix=[i for i in range(k) if mask>>i&1]
            neg=[i for i in ix if not bits>>i&1]
            for i in neg:c.x(i)
            ctrl_phase(c,ix,theta,n,method)
            for i in neg:c.x(i)

def schedule(p,mode):
    beta=math.asin(math.sqrt(p))
    opt=max(0,round(math.pi/(4*beta)-.5))
    if mode=='one':return [(math.pi,math.pi)]
    if mode=='standard':return [(math.pi,math.pi)]*opt
    k=max(0,math.floor(math.pi/(4*beta)-.5+1e-12))
    a=(2*k+1)*beta
    if abs(math.cos(a))<1e-10:return [(math.pi,math.pi)]*k
    cosphi=-math.cos(a)*math.cos(2*beta)/(math.sin(2*beta)*math.sin(a))
    phi=math.acos(max(-1,min(1,cosphi)))
    z=math.sin(beta)*math.sin(a)*complex(math.cos(phi),math.sin(phi))+math.cos(beta)*math.cos(a)
    v=1-math.cos(a)/(math.cos(beta)*z)
    assert abs(abs(v)-1)<1e-8
    return [(math.pi,math.pi)]*k+[(phi,math.atan2(v.imag,v.real))]

def build_opt(A,n,m,arm,f,sched,method):
    k=n if arm=='grover' else m
    # Only the relative-phase alternative uses extra clean workspace.
    c=QuantumCircuit(n+max(0,n-2) if method=='relative' else n)
    c.compose(A,qubits=range(n),inplace=True)
    fwidth=m if arm=='cci_projected' else n
    for theta,reflection in sched:
        optimized_mark(c,f,theta,n,fwidth,method)
        c.compose(A.inverse(),qubits=range(n),inplace=True)
        if method=='parity':
            parity_phase(c,[1]+[0]*((1<<k)-1),reflection,k)
        else:
            c.x(range(k));ctrl_phase(c,list(range(k)),reflection,n,method);c.x(range(k))
        c.compose(A,qubits=range(n),inplace=True)
    return c

def verify_and_build():
    rows=[]
    for N,w in CASES:
        n=2*w-3;m=w-2;t=time.perf_counter()
        full=oracle(N,w,False);projected=oracle(N,w,True)
        assert all(v==(math.prod(decode(x,w))==N) for x,v in enumerate(truth(full,n)))
        for x in range(1<<n):
            a,b=decode(x,w)
            if a*b%(1<<w)==N%(1<<w):assert truth(projected,m)[x&((1<<m)-1)]==truth(full,n)[x]
        arith_time=time.perf_counter()-t
        pg=sum(truth(full,n))/(1<<n);pc=sum(truth(projected,m))/(1<<m)
        # Verify every data-basis column of every oracle compiler at a general
        # phase, not just probabilities at pi. All ancillas return clean.
        for f,k in [(full,n),(projected,m)]:
            for method in ('anf','cube','relative','parity'):
                test=QuantumCircuit(n+max(0,n-2) if method=='relative' else n)
                optimized_mark(test,f,.713,n,k,method)
                from qiskit.quantum_info import Operator
                op=Operator(test).data
                for x in range(1<<n):
                    wanted=complex(math.cos(.713*truth(f,k)[x&((1<<k)-1)]),math.sin(.713*truth(f,k)[x&((1<<k)-1)]))
                    assert abs(op[x,x]-wanted)<1e-8,(N,method,x,op[x,x],wanted)
        uniform=QuantumCircuit(n);uniform.h(range(n))
        prep_variants=[('anf',prep(N,w)),('recursive',rcr_prep(N,w,'native'))]
        for boundary in ('selective','terminal'):
            c,info=phase_candidate(N,w,'native',boundary);prep_variants.append(('phase_'+boundary,c))
        for arm in ('grover','cci_full','cci_projected'):
            f=projected if arm=='cci_projected' else full
            p0=pg if arm=='grover' else pc
            av=[('uniform',uniform)] if arm=='grover' else prep_variants
            for mode in ('one','standard','exact'):
                sched=schedule(p0,mode)
                tag=tuple((round(a,12),round(b,12)) for a,b in sched)
                if mode=='standard' and tag==tuple((round(a,12),round(b,12)) for a,b in schedule(p0,'one')):continue
                if mode=='exact' and tag==tuple((round(a,12),round(b,12)) for a,b in schedule(p0,'one')):continue
                candidates=[]
                for prep_kind,A in av:
                    for method in ('anf','cube','relative','parity'):
                        # Deduplicate structurally equal circuits later.
                        t=time.perf_counter()
                        c=build_opt(A,n,m,arm,f,sched,method)
                        elapsed=time.perf_counter()-t
                        prob=Statevector.from_instruction(c).probabilities()
                        assert sum(prob[1<<n:])<1e-9,(N,arm,method)
                        p=success(prob[:1<<n],N,w)
                        expected=1. if mode=='exact' else math.sin((2*len(sched)+1)*math.asin(math.sqrt(p0)))**2
                        assert abs(p-expected)<1e-8,(N,arm,mode,method,p,expected)
                        name=f'N{N}_{arm}_{mode}'
                        s=dict(name=name,N=N,width=w,arm=arm,mode=mode,rounds=len(sched),phases=sched,
                            ideal_success=p,domain_size=1<<n,conditioned_size=1<<m,
                            marked_fraction_full=pg,marked_fraction_conditioned=pc,oracle_monomials=len(f),
                            arithmetic_symbolic_seconds=arith_time,synthesis_seconds=elapsed,compiler=method,prep_variant=prep_kind,
                            data_qubits=n,workspace_qubits=c.num_qubits-n,logical_ops=dict(c.count_ops()),
                            logical_depth=c.depth(),known_fraction_phase_choice=mode!='one')
                        candidates.append((s,c))
                rows.append(candidates)
    return rows

def main():
    d=dict(experiment='CCI_Grover_optimized_fair',research_lead='Chase Lunsford / CaMaLabs',
        utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
        status='PREFLIGHT_PENDING',paid_runtime_authorized=False,simulator_fallback=False,no_postselection=True,
        max_jobs=1,max_execution_time_seconds_per_job=CAP,shots_per_circuit=SHOTS,native_twoq_cap=TWO_CAP,
        comparison='Identical full arithmetic predicate and four exact phase compiler options for Grover and CCI; projected CCI separate; known marked fractions for matched phases; exponential classical symbolic/cube/parity specialization explicitly counted, no asymptotic claim.')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return 1
    try:
        rows=verify_and_build()
        d['ideal']=[dict(group[0][0],compiler_candidates=len(group)) for group in rows];save(d)
        token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
        if not token:raise RuntimeError('Missing IBM credential')
        opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
        if os.getenv('IBM_QUANTUM_INSTANCE','').strip():opts['instance']=os.getenv('IBM_QUANTUM_INSTANCE').strip()
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service)
        b=service.backend('ibm_fez')
        if b.configuration().simulator is not False or not b.status().operational:raise RuntimeError('Fez unavailable')
        assert_open_plan_submission(service,b)
        prov=snapshot(b,OUT,'benchmark');d['calibration']=prov
        cs=[];pre=[];skipped=[]
        random.Random(3841).shuffle(rows)
        for group in rows:
            s=group[0][0]
            try:
                candidates=[];t=time.perf_counter()
                # Predeclared equal compiler/seed menu per preparation variant.
                # Deduplicate identical QPY-independent circuit structures.
                seen=set();audit=[]
                for spec,logical in group:
                    key=(str(logical),str(logical.global_phase))
                    if key in seen:continue
                    seen.add(key)
                    c=logical.copy()
                    from qiskit import ClassicalRegister
                    cr=ClassicalRegister(spec['data_qubits'],'meas');c.add_register(cr)
                    c.measure(range(spec['data_qubits']),cr)
                    c=attach(c,prov)
                    for seed in (2075,2076,2077):
                        try:
                            pm=generate_preset_pass_manager(backend=b,optimization_level=3,seed_transpiler=seed)
                            isa=attach(pm.run(c),prov);two,depth,used=native_stats(isa)
                            audit.append(dict(compiler=spec['compiler'],prep=spec['prep_variant'],seed=seed,two=two,depth=depth))
                            candidates.append((two,depth,seed,used,isa,spec,c))
                        except Exception as e:audit.append(dict(compiler=spec['compiler'],prep=spec['prep_variant'],seed=seed,error=str(e)[:200]))
                if not candidates:raise RuntimeError('No valid compile')
                feasible=[x for x in candidates if x[0]<=TWO_CAP and x[1]<=DEPTH_CAP]
                two,depth,seed,used,isa,s,c=min(feasible or candidates,key=lambda x:(x[0],x[1],x[2],x[5]['workspace_qubits']))
                s=dict(s,compiler_search=audit)
                stat=dict(s,native_twoq=two,native_depth=depth,seed=seed,physical_qubits=used,transpile_seconds=time.perf_counter()-t)
                try:stat['estimated_duration_seconds']=float(isa.estimate_duration(b.target,unit='s'))
                except Exception:stat['estimated_duration_seconds']=None
                for label,qc in [('logical',c),('native',isa)]:
                    with (OUT/f"{s['name']}_{label}.qpy").open('wb') as f:qpy.dump(qc,f)
                if two>TWO_CAP or depth>DEPTH_CAP:skipped.append(dict(stat,reason='Common native resource cap'));continue
                pre.append(stat);cs.append(isa)
            except Exception as e:skipped.append(dict(s,reason=type(e).__name__+': '+str(e)[:250]))
        d['preflight']=pre;d['skipped']=skipped
        d['circuit_sha256']={p.name:sha256(p) for p in OUT.glob('*.qpy')};save(d)
        if not cs:raise RuntimeError('All circuits blocked by preflight')
        sampler=SamplerV2(mode=b,options={'max_execution_time':CAP,'dynamical_decoupling':{'enable':False},'twirling':{'enable_gates':False,'enable_measure':False}})
        assert assert_open_plan_submission(service,b)['open_plan_verified']
        d['status']='SUBMISSION_ATTEMPT';save(d)
        job=sampler.run(cs,shots=SHOTS);d['job_id']=job.job_id();save(d)
        print(json.dumps(dict(job_id=job.job_id())),flush=True)
        result=job.result(timeout=600);assert len(result)==len(cs)
        out=[]
        for pub,s in zip(result,pre):
            counts=pub.data.meas.get_counts();total=sum(counts.values())
            hits=sum(v for bit,v in counts.items() if math.prod(decode(int(bit,2),s['width']))==s['N'])
            p=hits/total;dur=s['estimated_duration_seconds']
            out.append(dict(s,counts=counts,shots=total,correct_pair_count=hits,unconditional_success=p,
                expected_shots_to_success=1/p if p else None,expected_native_twoq_per_success=s['native_twoq']/p if p else None,
                estimated_duration_per_success_seconds=dur/p if p and dur is not None else None))
        d['results']=out;d['status']='MEASURED_REAL_QPU';save(d);print(json.dumps(d,default=str),flush=True)
        return 0
    except Exception as e:
        d.update(status='STOPPED_NO_RETRY',reason=type(e).__name__+': '+str(e)[:400]);save(d)
        print(json.dumps(d,default=str),flush=True);return 1
if __name__=='__main__':raise SystemExit(main())
