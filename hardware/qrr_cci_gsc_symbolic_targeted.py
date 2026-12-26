"""GSC direct bilinear product phase. Public widths and fixed schedules only.
No candidate enumeration or factor predicate lookup in circuit generation.
"""
import os,json,math,random,time,cmath
from pathlib import Path
from datetime import datetime,timezone
from qiskit import QuantumCircuit,qpy
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission
from qrr_hardware_provenance import snapshot,attach,sha256
from qrr_cci_topology_carry_reuse import decode,native_stats
from qrr_cci_gsc_clean_state_fold import (folded_quotient,compact,sparse,validate_exact,
    public_modulus_width,phase_zero,topology_layout)
OUT=Path('results/real_qpu/cci_gsc_symbolic_targeted')
SHOTS=256;CAP=30;TWO_CAP=120;DEPTH_CAP=340

def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')

from qrr_cci_structural_ripple_carry import structural_marker
from collections import Counter
CASES=[(21,3),(91,4),(143,4),(209,5),(1517,6),(1591,6)]
SCHEDULES={'zero':[], 'one_pi':[(1,math.pi)], 'one_halfpi':[(1,math.pi/2)],
    'one_neg_halfpi':[(1,-math.pi/2)],'echo2':[(1,math.pi/2),(-1,math.pi/2)],
    'repeat2':[(1,math.pi),(1,math.pi)]}

# Fixed public phase schedules; no factor-dependent selection.
for t in (3,5,7):
    for j,beta in enumerate((math.pi,math.pi/2,-math.pi/2)):
        SCHEDULES[f'harmonic{t}_{j}']=[(t,beta)]
SCHEDULES['dyadic_echo']=[(1,math.pi/2),(-2,-math.pi/2)]

def bilinear(N,w,K,t=1):
    """Implement exp(i 2pi t(pq-N)/2**K) without a product register."""
    m=w-2;n=2*w-3;mod=1<<K;p0=(1<<(w-1))+1;q0=1
    c=QuantumCircuit(n)
    def angle(a):return math.tau*((t*a)%mod)/mod
    c.global_phase=angle(p0*q0-N)
    for i in range(m):
        a=angle(q0*(1<<(i+1)))
        if a:c.p(a,i)
    for j in range(w-1):
        a=angle(p0*(1<<(j+1)))
        if a:c.p(a,m+j)
    for i in range(m):
        for j in range(w-1):
            a=angle(1<<(i+j+2))
            if a:c.cp(a,i,m+j)
    return c

def prep(N,w,conditioned):
    m=w-2;n=2*w-3
    if not conditioned:
        c=QuantumCircuit(n);c.h(range(n));return c,list(range(n))
    low=folded_quotient(N,w,w,w-1,'adaptive',True)
    c=QuantumCircuit(low.num_qubits);c.h(range(m));c.compose(low,inplace=True)
    return compact(c,n),list(range(m))

def symbolic_phase(N,w,K,t):
    # Integer multilinear polynomial arithmetic on Boolean variables.
    # Modular inverse via geometric series around odd constant p0.
    # No candidate enumeration; symbolic expansion may grow exponentially.
    m=w-2;mod=1<<w;M=1<<K;p0=(1<<(w-1))+1
    def add(a,b,modulus):
        c=a.copy()
        for k,v in b.items():c[k]=(c.get(k,0)+v)%modulus
        return {k:v for k,v in c.items() if v}
    def mul(a,b,modulus):
        c={}
        for i,x in a.items():
            for j,y in b.items():c[i|j]=(c.get(i|j,0)+x*y)%modulus
        return {k:v for k,v in c.items() if v}
    # Derive quotient bits as Boolean ANF using symbolic ripple multiplication.
    # XOR on Boolean polynomials uses a+b-2ab over integers.
    def xor(a,b):return add(add(a,b,M),{k:-2*v for k,v in mul(a,b,M).items()},M)
    def bitadd(a,b):
        carry={};out=[]
        for x,y in zip(a,b):
            z=xor(x,y);out.append(xor(z,carry))
            carry=add(mul(x,y,M),mul(z,carry,M),M)
        return out
    p=[{0:1}]+[{1<<i:1} for i in range(m)]+[{0:1}]
    q=[{0:1}]+[{} for _ in range(w-1)]
    for k in range(1,w):
        prod=[{} for _ in range(w)]
        for j in range(k):
            row=[{} for _ in range(w)]
            for i in range(w-j):row[i+j]=mul(p[i],q[j],M)
            prod=bitadd(prod,row)
        q[k]=xor(prod[k],{0:1} if (N>>k)&1 else {})
    P={0:p0,**{1<<i:1<<(i+1) for i in range(m)}}
    Q={}
    for j,b in enumerate(q):Q=add(Q,{k:v*(1<<j) for k,v in b.items()},M)
    R=add(mul(P,Q,M),{0:-N},M)
    c=QuantumCircuit(m)
    for mask,v in sorted(R.items()):
        a=math.tau*((t*v)%M)/M
        if not a:continue
        wires=[i for i in range(m) if mask>>i&1]
        if not wires:c.global_phase+=a
        elif len(wires)==1:c.p(a,wires[0])
        elif len(wires)==2:c.cp(a,*wires)
        else:c.mcp(a,wires[:-1],wires[-1])
    return c

def make(N,w,K,mode,arm):
    m=w-2;n=2*w-3;A,active=prep(N,w,arm in ('direct_conditioned','direct_symbolic'))
    if arm=='grover_structural':
        marker=structural_marker(N,w,math.pi,False)
        c=QuantumCircuit(marker.num_qubits);c.compose(A,qubits=range(n),inplace=True)
        c.compose(marker,inplace=True);c.h(range(n));phase_zero(c,list(range(n)),math.pi);c.h(range(n))
        return compact(c,n)
    if arm=='direct_symbolic':
        c=QuantumCircuit(A.num_qubits);c.h(range(m))
        for t,beta in SCHEDULES[mode]:
            c.compose(symbolic_phase(N,w,K,t),qubits=range(m),inplace=True)
            c.h(range(m));phase_zero(c,list(range(m)),beta);c.h(range(m))
        # Materialize quotient only once at final readout.
        c.h(range(m));c.compose(A,inplace=True)
        return compact(c,n)
    c=A.copy()
    for t,beta in SCHEDULES[mode]:
        c.compose(bilinear(N,w,K,t),qubits=range(n),inplace=True)
        c.compose(A.inverse(),inplace=True);phase_zero(c,active,beta);c.compose(A,inplace=True)
    return compact(c,n)

def labels_for(N,w,conditioned):
    m=w-2;n=2*w-3
    # Validation/decoding only. Never passed to circuit generation.
    return {x: math.prod(decode(x,w))-N for x in range(1<<n)
        if not conditioned or (math.prod(decode(x,w))-N)%(1<<w)==0}

def summarize_alias(labels,K,t=1):
    mod=1<<K
    aliases=[r for r in labels.values() if (t*r)%mod==0]
    nonzero=[min((t*r)%mod,(-t*r)%mod) for r in labels.values() if (t*r)%mod]
    return dict(domain_size=len(labels),exact_solution_count=sum(r==0 for r in labels.values()),
        zero_phase_count=len(aliases),false_alias_count=sum(r!=0 for r in aliases),
        minimum_nonzero_phase_gap_radians=math.tau*min(nonzero)/mod if nonzero else None,
        residual_phase_multiplicities=dict(Counter(str((t*r)%mod) for r in labels.values())))

def verify_and_build():
    rows=[];aliases=[]
    for N,w in CASES:
        m=w-2;n=2*w-3;full=public_modulus_width(N,w)
        full_labels=labels_for(N,w,False);cond=labels_for(N,w,True)
        assert len(cond)==1<<m
        A,_=prep(N,w,True);v=sparse(A)
        assert set(v)==set(cond) and all(abs(a-1/math.sqrt(len(cond)))<1e-8 for a in v.values())
        for K in range(w,full+1):
            for t in (1,-1,2,3,5,7,-2):
                oracle=bilinear(N,w,K,t);mod=1<<K
                for x,r in full_labels.items():
                    z=cmath.exp(1j*math.tau*((t*r)%mod)/mod)
                    got=sparse(oracle,x)
                    assert set(got)=={x} and abs(got[x]-z)<1e-8,(N,K,t,x)
                    assert (abs(got[x]-1)<1e-8)==((t*r)%mod==0),(N,K,t,x)
                for arm,labels in [('direct_conditioned',cond),('direct_uniform',full_labels)]:
                    a=summarize_alias(labels,K,t)
                    if K==full and abs(t)==1:assert a['false_alias_count']==0
                    aliases.append(dict(N=N,width=w,modulus_width=K,phase_multiplier=t,arm=arm,
                        phase_basis_columns_verified=len(full_labels),**a))
        specs=[('direct_conditioned',w,'zero'),('direct_uniform',w,'zero')]
        for K in range(w+1,full+1):
            for mode in ('one_pi','one_halfpi','one_neg_halfpi',*[x for x in SCHEDULES if x.startswith('harmonic')]):
                specs.append(('direct_conditioned',K,mode))
            if K in (w+1,full):
                for mode in ('one_pi','one_halfpi','one_neg_halfpi'):
                    specs.append(('direct_uniform',K,mode))
            if K==full:
                for mode in ('echo2','repeat2','dyadic_echo'):
                    specs.append(('direct_conditioned',K,mode))
        specs += [('direct_symbolic',K,mode) for arm,K,mode in specs if arm=='direct_conditioned']
        specs.append(('grover_structural',full,'one_pi'))
        for arm,K,mode in specs:
            labels=cond if arm in ('direct_conditioned','direct_symbolic') else full_labels
            M=len(labels);good=sum(r==0 for r in labels.values())
            start=time.perf_counter();c=make(N,w,K,mode,arm);gen=time.perf_counter()-start
            v=sparse(c);assert all(x<1<<n for x in v),(N,arm,K,mode,'scratch leak')
            a={x:1/math.sqrt(M)+0j for x in labels}
            if arm=='grover_structural':
                for x,r in labels.items():
                    if r==0:a[x]*=-1
                mean=sum(a.values())/M
                a={x:z-2*mean for x,z in a.items()}
            else:
                for t,beta in SCHEDULES[mode]:
                    a={x:z*cmath.exp(1j*math.tau*((t*labels[x])%(1<<K))/(1<<K)) for x,z in a.items()}
                    mean=sum(a.values())/M
                    a={x:z+(cmath.exp(1j*beta)-1)*mean for x,z in a.items()}
            err=max(abs(v.get(x,0)-a.get(x,0)) for x in set(v)|set(a))
            assert err<1e-8 and abs(sum(abs(z)**2 for z in v.values())-1)<1e-8,(N,arm,K,mode,err)
            p=sum(abs(v.get(x,0))**2 for x,r in labels.items() if r==0)
            modp=sum(abs(v.get(x,0))**2 for x,r in labels.items() if r%(1<<K)==0)
            theta=math.asin(math.sqrt(good/M))
            rounds=1 if arm=='grover_structural' else len(SCHEDULES[mode])
            formula=math.sin((2*rounds+1)*theta)**2
            if arm=='grover_structural':assert abs(p-formula)<1e-8
            phase_ops=dict((symbolic_phase(N,w,K,1) if arm=='direct_symbolic' else bilinear(N,w,K)).count_ops()) if arm.startswith('direct') and rounds else {}
            # Public, fixed policy: intermediate K only for conditioned one-round;
            # include all logically tested configurations at native preflight.
            row=dict(name=f'N{N}_{arm}_K{K}_{mode}',N=N,width=w,arm=arm,mode=mode,
                prefix_bits=K-w,modulus_width=K,full_prefix_bits=full-w,exact_by_public_bound=K>=full,
                phase_profile='bilinear' if arm.startswith('direct') else 'exact_product_marker',
                ideal_success=p,ideal_modular_success=modp,ideal_modular_false_positive_probability=max(0,modp-p),
                baseline_factor_probability=good/M,ideal_exact_grover_same_domain_same_rounds=formula,
                exact_grover_one_round_uniform=math.sin(3*math.asin(math.sqrt(good/len(full_labels))))**2,
                data_qubits=n,workspace_qubits=c.num_qubits-n,logical_ops=dict(c.count_ops()),logical_depth=c.depth(),
                oracle_phase_ops=phase_ops,oracle_workspace_qubits=0 if arm.startswith('direct') else None,
                generator_seconds=gen,amplitude_validation_max_error=err,
                phase_schedule=SCHEDULES[mode] if arm.startswith('direct') else 'exact marker pi + reflection pi')
            rows.append((row,c))
    return rows,aliases

def archive_baselines():
    files={'progressive':'results/real_qpu/cci_gsc_progressive_modular/receipt_51773252865.json',
        'optimized_grover':'results/real_qpu/cci_grover_optimized_fair/receipt_51754742962.json'}
    keys=('name','N','width','arm','mode','phase_profile','modulus_width','ideal_success','baseline_factor_probability',
          'native_twoq','native_depth','workspace_qubits','logical_ops','unconditional_success','shots','known_fraction_phase_choice')
    result={}
    for name,path in files.items():
        receipt=json.loads(Path(path).read_text())
        def pick(rows):return [{k:r[k] for k in keys if k in r} for r in rows
            if name=='progressive' or r.get('arm')=='grover']
        result[name]=dict(path=path,workflow_run=receipt.get('workflow_run'),job_id=receipt.get('job_id'),
            status=receipt.get('status'),ideal=pick(receipt.get('ideal',[])),measured=pick(receipt.get('results',[])),
            preflight=pick(receipt.get('preflight',[])),
            caveat='Archived calibration, not a simultaneous hardware comparison; optimized oracle may use a derived predicate and marked fraction.')
    return result

def main():
    d=dict(experiment='CCI_GSC_symbolic_targeted',research_lead='Chase Lunsford / CaMaLabs',
        utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
        status='PREFLIGHT_PENDING',paid_runtime_authorized=False,simulator_fallback=False,no_postselection=True,
        max_jobs=1,max_execution_time_seconds_per_job=CAP,shots_per_circuit=SHOTS,native_twoq_cap=TWO_CAP,
        comparison='Direct product phase versus progressive GSC, uniform direct phase and exact structural Grover. Fixed public schedules, no solution-specific phase selection or postselection; gates and aliasing recorded.')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return 1
    try:
        # Public synthetic odd inputs; measure compiler growth without enumerating factors.
        scaling=[]
        for w in range(3,13):
            N=(1<<(2*w-1))+3
            K=2*w
            start=time.perf_counter()
            c=symbolic_phase(N,w,K,1)
            scaling.append(dict(width=w,candidate_bits=w-2,modulus_width=K,seconds=time.perf_counter()-start,
                logical_ops=dict(c.count_ops()),logical_depth=c.depth(),phase_terms=len(c.data),
                maximum_phase_arity=max((len(op.qubits) for op in c.data),default=0)))
        d['symbolic_scaling_probe']=scaling;save(d)
        rows,aliases=verify_and_build()
        d['phase_alias_audit']=aliases;d['archived_baselines']=archive_baselines()
        d['ideal']=[s for s,c in rows];save(d)
        print(json.dumps(dict(validation='PASS',ideal=d['ideal'],phase_alias_audit=aliases),default=str),flush=True)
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
        for s,c in rows:
            try:
                from qiskit import ClassicalRegister
                cr=ClassicalRegister(s['data_qubits'],'meas');c.add_register(cr)
                c.measure(range(s['data_qubits']),cr);c=attach(c,prov)
                candidates=[];t=time.perf_counter()
                layouts=[('automatic',None)]
                audit=[]
                if s['N'] in (21,91,143) or s['mode']=='zero':
                    try:
                        hinted=topology_layout(b,c,s['data_qubits'])
                        if hinted is not None:layouts.append(('screened_core_extension',hinted))
                    except Exception as e:audit.append(dict(policy='screened_core_extension',error=type(e).__name__+': '+str(e)[:200]))
                for label,layout in layouts:
                    try:
                        pm=generate_preset_pass_manager(backend=b,optimization_level=3,seed_transpiler=2075,initial_layout=layout)
                        isa=attach(pm.run(c),prov);two,depth,used=native_stats(isa)
                        candidates.append((two,depth,2075,used,isa,label))
                        audit.append(dict(policy=label,initial_layout=layout,two=two,depth=depth,physical_qubits=used))
                    except Exception as e:audit.append(dict(policy=label,error=str(e)[:200]))
                if not candidates:raise RuntimeError('All layout candidates failed')
                # Same resource criterion for all candidates; no factor outcomes
                # enter the selection. Record automatic and hinted placement.
                two,depth,seed,used,isa,label=min(candidates,key=lambda x:x[:3])
                s=dict(s,layout_policy=label,layout_search=audit)
                stat=dict(s,native_twoq=two,native_depth=depth,seed=seed,physical_qubits=used,transpile_seconds=time.perf_counter()-t)
                try:stat['estimated_duration_seconds']=float(isa.estimate_duration(b.target,unit='s'))
                except Exception:stat['estimated_duration_seconds']=None
                for label,qc in [('logical',c),('native',isa)]:
                    with (OUT/f"{s['name']}_{label}.qpy").open('wb') as f:qpy.dump(qc,f)
                if two>TWO_CAP or depth>DEPTH_CAP:skipped.append(dict(stat,reason='Common native resource cap'));continue
                pre.append(stat);cs.append(isa)
            except Exception as e:skipped.append(dict(s,reason=type(e).__name__+': '+str(e)[:250]))
        d['feasible_candidates']=pre;d['skipped']=skipped
        best={}
        for i,s in enumerate(pre):
            key=(s['N'],s['arm'],s['prefix_bits'],s['mode'],s['phase_profile'])
            if key not in best or (s['native_twoq'],s['native_depth'])<(pre[best[key]]['native_twoq'],pre[best[key]]['native_depth']):best[key]=i
        # Predeclared retrospective targets, not a claim of blind schedule selection.
        targets=[(143,8,'dyadic_echo'),(91,8,'one_halfpi'),(143,8,'one_halfpi'),
                 (1591,11,'harmonic5_1'),(209,9,'one_halfpi'),(1517,7,'harmonic5_0')]
        pinned=[]
        for N,K,mode in targets:
            for arm in ('direct_symbolic','direct_conditioned'):
                group=[i for i in best.values() if pre[i]['N']==N and pre[i]['arm']==arm and pre[i]['modulus_width']==K and pre[i]['mode']==mode]
                if group:pinned.append(min(group,key=lambda i:(pre[i]['native_twoq'],pre[i]['native_depth'])))
        for N,w in CASES:
            for arm in ('direct_symbolic','direct_conditioned','direct_uniform','grover_structural'):
                group=[i for i in best.values() if pre[i]['N']==N and pre[i]['arm']==arm and (pre[i]['mode']=='zero' or arm=='grover_structural')]
                if group:pinned.append(min(group,key=lambda i:(pre[i]['native_twoq'],pre[i]['native_depth'])))
        # Remaining slots cover larger widths rather than repeating low-width harmonics.
        extra=sorted(best.values(),key=lambda i:(pre[i]['arm']!='direct_symbolic',-pre[i]['width'],pre[i]['native_twoq'],pre[i]['native_depth'],pre[i]['name']))
        indices=list(dict.fromkeys(pinned+extra))[:32]
        d['retrospective_pinned_controls']=[pre[i]['name'] for i in pinned]
        d['requested_targets']=targets
        selected=set(indices)
        d['resource_feasible_not_submitted']=[s for i,s in enumerate(pre) if i not in selected]
        pre=[pre[i] for i in indices];cs=[cs[i] for i in indices]
        d['preflight']=pre
        d['circuit_sha256']={p.name:sha256(p) for p in OUT.glob('*.qpy')};save(d)
        if not cs:
            d['status']='PREFLIGHT_ONLY_NO_FEASIBLE_HARDWARE';save(d);print(json.dumps(d,default=str),flush=True);return 0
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
            mod_hits=sum(v for bit,v in counts.items() if (math.prod(decode(int(bit,2),s['width']))-s['N'])%(1<<s['modulus_width'])==0)
            p=hits/total;dur=s['estimated_duration_seconds']
            out.append(dict(s,counts=counts,shots=total,correct_pair_count=hits,unconditional_success=p,
                modular_success=mod_hits/total,modular_false_positive_probability=(mod_hits-hits)/total,
                expected_shots_to_success=1/p if p else None,expected_native_twoq_per_success=s['native_twoq']/p if p else None,
                estimated_duration_per_success_seconds=dur/p if p and dur is not None else None))
        d['results']=out;d['status']='MEASURED_REAL_QPU';save(d);print(json.dumps(d,default=str),flush=True)
        return 0
    except Exception as e:
        d.update(status='STOPPED_NO_RETRY',reason=type(e).__name__+': '+str(e)[:400]);save(d)
        print(json.dumps(d,default=str),flush=True);return 1
if __name__=='__main__':raise SystemExit(main())
