"""Forward GSC arithmetic: joint population and complementary coherence witnesses.
Public generic 2-bit addition, no factor oracle, no post-selection.
"""
import json,os,math
from pathlib import Path
from datetime import datetime,timezone
from qiskit import QuantumCircuit,qpy
from qiskit.quantum_info import Statevector
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from qrr_stitched_arithmetic_audit import circuit
from qrr_hardware_provenance import snapshot,attach,sha256
from ibm_runtime_guard import assert_open_plan_submission

OUT=Path('results/real_qpu/gsc_topology_matched')
SHOTS=256;CAP=15;W=2
N=max(circuit(W,b)[0] for b in (1,2))+1
REF=N-1
def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,indent=2,default=str)+'\n')
def emit(d):print(json.dumps(d,default=str),flush=True)
def fail(d,reason):
    d.update(status='PREFLIGHT_BLOCKED',reason=reason);save(d);emit(d);return 1
def make(block,a,mode):
    # (|0,1,1,0> + |a,1,(a+1)%(1<<W),1>)/sqrt(2) after addition.
    _,g=circuit(W,block)
    q=QuantumCircuit(N,N)
    q.h(REF);q.x(W)
    for i in range(W):
        if a>>i&1:q.cx(REF,i)
    for t in g:
        if len(t)==2:q.cx(*t)
        else:q.ccx(*t)
    lo=(1<<W)|(1<<(2*W))
    hi=a|(1<<W)|(((a+1)%(1<<W))<<(2*W))|(1<<REF)
    diff=lo^hi
    if mode=='X':
        for i in range(N):
            if diff>>i&1:q.h(i)
    q.measure(range(N),range(N))
    return q,dict(block=block,a_high=a,mode=mode,lo=lo,hi=hi,diff=diff)
def accepts(x,m):
    if m['mode']=='Z':return x in (m['lo'],m['hi'])
    # Test X parity on varying positions AND fixed Z bits elsewhere.
    return ((x&m['diff']).bit_count()%2==0 and
            (x&~m['diff'])==(m['lo']&~m['diff']))
def main():
    d=dict(experiment='GSC_topology_matched_forward_arithmetic',
        width=W,research_lead='Chase Lunsford / CaMaLabs',utc=datetime.now(timezone.utc).isoformat(),
        git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
        status='PREFLIGHT_PENDING',shots_per_circuit=SHOTS,max_jobs=1,
        max_execution_time_seconds=CAP,paid_runtime_authorized=False,
        simulator_fallback=False,postselection=False,results=[],preflight=[],ideal_checks=[])
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return fail(d,'No automatic repeats.')
    try:
        # Independent ideal check before any QPU submission.
        specs=[]
        for a in (1,3):
            for b in (1,2):
                for mode in ('Z','X'):
                    qc,m=make(b,a,mode)
                    p=Statevector.from_instruction(qc.remove_final_measurements(inplace=False)).probabilities()
                    m['ideal_success']=float(sum(v for x,v in enumerate(p) if accepts(x,m)))
                    d['ideal_checks'].append(dict(m));save(d)
                    assert abs(m['ideal_success']-1)<1e-10, (a,b,mode,m['ideal_success'])
                    if mode=='Z':
                        assert abs(p[m['lo']]-.5)<1e-10 and abs(p[m['hi']]-.5)<1e-10, (a,b,mode)
                    specs.append((qc,m))
        token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
        if not token:return fail(d,'Missing IBM credential.')
        opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
        inst=os.getenv('IBM_QUANTUM_INSTANCE','').strip()
        if inst:opts['instance']=inst
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service)
        backend=service.backend('ibm_fez')
        if backend.configuration().simulator is not False or not backend.status().operational:
            return fail(d,'Physical operational Fez not verified.')
        assert_open_plan_submission(service,backend)
        d.update(backend=backend.name,verified_plan='open')
        prov=snapshot(backend,OUT,'compile');d['compile_calibration']=prov
        # Fixed logical circuits, same routing seed in every arm. Only placement changes.
        prev=json.loads(Path('results/real_qpu/gsc_forward_w2_corrected/receipt.json').read_text())
        assert prev['status']=='MEASURED_REAL_QPU' and prev['job_id']=='dcmndcpkg2os73epl5ug'
        baseline=tuple(prev['preflight'][0]['physical_layout'])
        layouts={baseline:'previous_layout'}
        for anchor in (0,4):
            for seed in (11,101,2075,4217):
                pm=generate_preset_pass_manager(backend=backend,optimization_level=2,seed_transpiler=seed)
                candidate=tuple(pm.run(specs[anchor][0]).layout.initial_index_layout(filter_ancillas=True))
                if len(candidate)==N:layouts.setdefault(candidate,f'anchor{anchor}_seed{seed}')
        def compile_layout(layout,source):
            group=[]
            for logical,original in specs:
                m=dict(original);attach(logical,prov)
                pm=generate_preset_pass_manager(backend=backend,optimization_level=2,
                    seed_transpiler=2075,initial_layout=list(layout))
                isa=attach(pm.run(logical),prov)
                initial=tuple(isa.layout.initial_index_layout(filter_ancillas=True))
                assert initial==layout,(initial,layout)
                two=sum(len(i.qubits)==2 and i.operation.name!='barrier' for i in isa.data)
                duration=float(isa.estimate_duration(backend.target))*1e6
                m.update(name=f"a{m['a_high']}_block{m['block']}_{m['mode']}",
                    depth=isa.depth(),native_twoq=two,estimated_duration_us=duration,
                    physical_layout=list(initial),eligible=two<=250 and isa.depth()<=600,
                    calibration_sha256=prov['calibration_sha256'])
                group.append((m,isa,logical))
            stitched=[m for m,_,_ in group if m['block']==1]
            summary=dict(source=source,layout=list(layout),eligible=all(m['eligible'] for m,_,_ in group),
                stitched_twoq=sum(m['native_twoq'] for m in stitched),
                stitched_duration_us=sum(m['estimated_duration_us'] for m in stitched),
                all_twoq=sum(m['native_twoq'] for m,_,_ in group),
                all_duration_us=sum(m['estimated_duration_us'] for m,_,_ in group),
                max_duration_us=max(m['estimated_duration_us'] for m,_,_ in group))
            return summary,group
        d['layout_candidates']=[]
        base,basegroup=compile_layout(baseline,'previous_layout')
        d['layout_candidates'].append(base);save(d)
        if not base['eligible']:return fail(d,'Baseline exceeds frozen caps.')
        best=None
        for layout,source in layouts.items():
            if layout==baseline:continue
            summary,group=compile_layout(layout,source)
            d['layout_candidates'].append(summary);save(d)
            if not summary['eligible']:continue
            # Predeclared Pareto rule on stitched costs; no hardware measurements used.
            if summary['stitched_twoq']>base['stitched_twoq'] or summary['stitched_duration_us']>base['stitched_duration_us']+1e-9:continue
            if summary['stitched_twoq']==base['stitched_twoq'] and summary['stitched_duration_us']>=base['stitched_duration_us']-1e-9:continue
            key=(summary['stitched_twoq'],summary['stitched_duration_us'],summary['all_twoq'],summary['all_duration_us'])
            if best is None or key<best[0]:best=(key,summary,group)
        if best is None:return fail(d,'No distinct eligible layout improves stitched resource costs; no QPU submission.')
        d['baseline_layout']=base;d['selected_layout']=best[1]
        selected=[]
        for arm,group in [('baseline',basegroup),('topology',best[2])]:
            for m,isa,logical in group:
                m.update(arm=arm,name=arm+'_'+m['name'])
                d['preflight'].append(m);selected.append((m,isa))
                for label,c in [('logical',logical),('native',isa)]:
                    with (OUT/f"{m['name']}_{label}.qpy").open('wb') as f:qpy.dump(c,f)
        d['circuit_sha256']={p.name:sha256(p) for p in OUT.glob('*.qpy')}
        save(d);emit(dict(event='preflight',baseline=base,selected=best[1],circuits=d['preflight']))
        assert len(selected)==16
        d['submission_calibration']=snapshot(backend,OUT,'submission')
        # Baseline: DD off, no randomized compiling. No hidden mitigation.
        sampler=SamplerV2(mode=backend,options={'max_execution_time':CAP,
            'dynamical_decoupling':dict(enable=False),
            'twirling':dict(enable_gates=False,enable_measure=False)})
        assert assert_open_plan_submission(service,backend)['open_plan_verified']
        d.update(status='SUBMISSION_ATTEMPT',final_open_plan_proof=True);save(d)
    except Exception as e:
        if isinstance(e,AssertionError):d['assertion_detail']=str(e)
        return fail(d,'Preflight: '+type(e).__name__)
    try:
        job=sampler.run([isa for _,isa in selected],shots=SHOTS)
        d.update(status='SUBMITTED_REAL_QPU',job_id=job.job_id());save(d)
        emit(dict(event='REAL_QPU_SUBMITTED',job_id=d['job_id'],backend=d['backend']))
    except Exception as e:
        d.update(status='SUBMISSION_UNCONFIRMED_NO_RETRY',reason=type(e).__name__);save(d);emit(d);return 1
    try:
        res=job.result(timeout=600);assert len(res)==len(selected)
        for (m,_),pub in zip(selected,res):
            counts=pub.data.c.get_counts();assert sum(counts.values())==SHOTS
            success=sum(v for k,v in counts.items() if accepts(int(k,2),m))/SHOTS
            d['results'].append(dict(**m,counts=counts,success_probability=success))
        d['paired_witnesses']=[]
        for arm in ('baseline','topology'):
            for a in (1,3):
                for block in (1,2):
                    z,x=[r['success_probability'] for r in d['results']
                         if r['a_high']==a and r['block']==block and r['arm']==arm]
                    d['paired_witnesses'].append(dict(arm=arm,a_high=a,block=block,z=z,x=x,
                        fidelity_lower_bound_point_estimate=max(0.,z+x-1.)))
        try:d['usage']=job.metrics().get('usage')
        except Exception:pass
        d['status']='MEASURED_REAL_QPU'
    except Exception as e:d.update(status='SUBMITTED_RESULT_PENDING_OR_ERROR',reason=type(e).__name__)
    save(d);emit(d);return 0
if __name__=='__main__':raise SystemExit(main())
