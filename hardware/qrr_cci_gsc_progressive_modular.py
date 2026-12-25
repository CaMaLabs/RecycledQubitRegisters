"""GSC progressive modular constraints. Public widths and fixed phases only.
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
OUT=Path('results/real_qpu/cci_gsc_progressive_modular')
SHOTS=256;CAP=30;TWO_CAP=120;DEPTH_CAP=340

def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')

def phases(profile,s,theta):
    if profile=='hard':return [(s,theta)]
    # Total phase on a perfectly cohesive residual is theta. A candidate
    # satisfying only short prefixes accumulates a smaller phase.
    return [(j,theta/s) for j in range(1,s+1)]

def make(N,w,s,mode,profile,style):
    m=w-2;n=2*w-3;low=folded_quotient(N,w,w,w-1,style,True)
    if s==0:
        c=QuantumCircuit(low.num_qubits);c.h(range(m));c.compose(low,inplace=True);return compact(c,n)
    K=w+s;theta=math.pi if mode=='one_pi' else math.pi/2
    u=folded_quotient(N,w,K,w-1,style,False)
    c=QuantumCircuit(u.num_qubits);c.h(range(m));c.compose(u,inplace=True)
    for j,angle in phases(profile,s,theta):phase_zero(c,list(range(n,n+j)),angle)
    c.compose(u.inverse(),inplace=True)
    c.h(range(m));phase_zero(c,list(range(m)),theta);c.h(range(m))
    mapping=list(range(n))+list(range(m+K-1,m+K-1+low.num_qubits-n))
    c.compose(low,qubits=mapping,inplace=True);return compact(c,n)

def verify_and_build():
    rows=[]
    for N,w in [(21,3),(91,4),(143,4),(209,5),(1517,6),(1591,6)]:
        m=w-2;n=2*w-3;M=1<<m;full=public_modulus_width(N,w)-w
        labels=[]
        for x in range(M):
            p=(1<<(w-1))+1+2*x;q=N*pow(p,-1,1<<w)%(1<<w)
            labels.append((x+((q>>1)<<m),(N-p*q)//(1<<w),p*q==N))
        specs=[(0,'zero','hard','adaptive')]
        # Predetermined levels; stop at two extra bits for the wider cases.
        limit=full if w<=5 else min(full,2)
        for s in range(1,limit+1):
            for mode in ('one_pi','one_halfpi'):
                specs.append((s,mode,'hard','adaptive'))
                if s==full and w<=5:specs.append((s,mode,'hard','sparse'))
                if s>=2 and s in (2,limit):specs.append((s,mode,'nested','adaptive'))
        checked=set()
        for s,mode,profile,style in specs:
            K=w+s
            if (s,style) not in checked:
                u=folded_quotient(N,w,K,w-1,style,s==0)
                for x,(out,r,ok) in enumerate(labels):
                    high=r%(1<<s);validate_exact(sparse(u,x),out+(high<<n))
                    if s==full:assert (high==0)==ok
                checked.add((s,style))
            t=time.perf_counter();c=make(N,w,s,mode,profile,style);gen=time.perf_counter()-t
            v=sparse(c);assert all(x<1<<n for x in v),(N,s,mode,profile)
            theta=0 if s==0 else math.pi if mode=='one_pi' else math.pi/2
            ph=phases(profile,s,theta) if s else []
            z=cmath.exp(1j*theta)
            a={out:cmath.exp(1j*sum(angle for j,angle in ph if r%(1<<j)==0)) for out,r,ok in labels}
            mean=sum(a.values())/M
            expected={out:(a[out]+(z-1)*mean)/math.sqrt(M) for out,r,ok in labels}
            assert all(abs(v.get(x,0)-expected.get(x,0))<1e-8 for x in set(v)|set(expected)),(N,s,mode,profile,style)
            p=float(sum(abs(v.get(out,0))**2 for out,r,ok in labels if ok))
            mod=float(sum(abs(v.get(out,0))**2 for out,r,ok in labels if r%(1<<s)==0))
            row=dict(name=f'N{N}_S{s}_{mode}_{profile}_{style}',N=N,width=w,arm='progressive',mode=mode,
                prefix_bits=s,modulus_width=K,full_prefix_bits=full,exact_by_public_bound=s>=full,
                phase_profile=profile,variant=style,ideal_success=p,ideal_modular_success=mod,
                ideal_modular_false_positive_probability=mod-p,baseline_factor_probability=sum(ok for out,r,ok in labels)/M,
                data_qubits=n,workspace_qubits=c.num_qubits-n,logical_ops=dict(c.count_ops()),logical_depth=c.depth(),
                generator_seconds=gen,phase_schedule=ph,phase_selection='Fixed public schedule, never selected from marked fraction')
            rows.append((row,c))
    return rows

def main():
    d=dict(experiment='CCI_GSC_progressive_modular',research_lead='Chase Lunsford / CaMaLabs',
        utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
        status='PREFLIGHT_PENDING',paid_runtime_authorized=False,simulator_fallback=False,no_postselection=True,
        max_jobs=1,max_execution_time_seconds_per_job=CAP,shots_per_circuit=SHOTS,native_twoq_cap=TWO_CAP,
        comparison='Public progressive modulus widths and fixed hard or nested phase constraints in a single arithmetic compute/uncompute. No solution-dependent phase or truth-table lookup. Track true factor recovery and modular false positives separately.')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return 1
    try:
        rows=verify_and_build()
        d['ideal']=[s for s,c in rows];save(d)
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
            key=(s['N'],s['prefix_bits'],s['mode'],s['phase_profile'])
            if key not in best or (s['native_twoq'],s['native_depth'])<(pre[best[key]]['native_twoq'],pre[best[key]]['native_depth']):best[key]=i
        indices=list(best.values());pre=[pre[i] for i in indices];cs=[cs[i] for i in indices]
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
