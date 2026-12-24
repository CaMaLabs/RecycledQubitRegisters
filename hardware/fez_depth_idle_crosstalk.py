"""One bounded generic Fez depth, idle, and concurrency diagnostic.
Fixed physical edges; no factor-specific logic, no automatic retry.
"""
import json,os,math,hashlib
from datetime import datetime,timezone
from pathlib import Path
from qiskit import QuantumCircuit,qpy
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission

OUT=Path('results/real_qpu/fez_depth_idle_crosstalk')
SHOTS=128
CAP_SECONDS=30
EDGES=((23,24),(68,69),(103,104),(136,143))
DEPTHS=(2,8,16,32,64)
IDLES_US=(2.,10.,30.)

def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')
def log(d):print(json.dumps(d,default=str),flush=True)
def block(d,reason):
    d.update(status='PREFLIGHT_BLOCKED',reason=reason);save(d);log(d);return 1

def echo(arms,native_cz,mode='parallel',delay_ticks=0):
    """Each arm is an independently reversible H-CX, CX-H block."""
    n=2*arms;qc=QuantumCircuit(n,n)
    def cycle(ids):
        for j in ids:qc.h(2*j);qc.cx(2*j,2*j+1)
        qc.barrier()
        if delay_ticks:
            for j in ids:qc.delay(delay_ticks,[2*j,2*j+1],unit='dt')
            qc.barrier()
        for j in ids:qc.cx(2*j,2*j+1);qc.h(2*j)
        qc.barrier()
    if mode=='serial':
        for j in range(arms):
            for _ in range(native_cz//2):cycle([j])
    else:
        for _ in range(native_cz//2):cycle(range(arms))
    qc.measure(range(n),range(n))
    return qc

def metrics(counts,n):
    total=sum(counts.values());assert total==SHOTS
    out=dict(success_probability=counts.get('0'*n,0)/total,
        mean_hamming=sum(k.count('1')*v for k,v in counts.items())/total)
    out['per_edge_success']=[sum(v for k,v in counts.items() if k[::-1][2*i:2*i+2]=='00')/total
                             for i in range(n//2)]
    if n==4:
        a,b=out['per_edge_success'];out['joint_minus_independent']=out['success_probability']-a*b
    return out

def main():
    d=dict(experiment='Fez_generic_depth_idle_concurrency',research_lead='Chase Lunsford / CaMaLabs',
        utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
        status='PREFLIGHT_PENDING',paid_runtime_authorized=False,shots_per_circuit=SHOTS,max_jobs=1,
        max_execution_time_seconds=CAP_SECONDS,max_circuits=40,max_twoq_per_circuit=128,max_depth=1600,
        submission_performed=False,job_id=None,simulator_fallback=False,measurements=[])
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return block(d,'No automatic resubmission.')
    token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
    if not token:return block(d,'IBM credential unavailable.')
    opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
    inst=os.getenv('IBM_QUANTUM_INSTANCE','').strip()
    if inst:opts['instance']=inst
    try:
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service)
        backend=service.backend('ibm_fez')
        if backend.configuration().simulator is not False or not backend.status().operational:
            return block(d,'Physical operational Fez not verified.')
        assert_open_plan_submission(service,backend)
        actual_edges={tuple(sorted(q)) for q in backend.target['cz'] if q is not None and len(q)==2}
        assert all(e in actual_edges for e in EDGES)
        props=backend.properties()
        d.update(backend=backend.name,verified_plan='open',backend_qubits=backend.num_qubits,dt=backend.dt,
                 calibration_timestamp=getattr(props,'last_update_date',None),edges=EDGES,
                 concurrency_note='Fixed disjoint edges; serial vs parallel also changes timing, so differences are not a pure crosstalk estimate.')
        if props is not None:(OUT/'calibration.json').write_text(json.dumps(props.to_dict(),default=str,indent=2))
        specs=[]
        for k in DEPTHS:
            for e in EDGES:specs.append((dict(mode='depth',edges=[e],cz_per_edge=k,idle_us=0.),echo(1,k)))
        for us in IDLES_US:
            ticks=max(16,round(us*1e-6/float(backend.dt)/16)*16)
            for e in EDGES:
                specs.append((dict(mode='idle',edges=[e],cz_per_edge=2,idle_us=ticks*float(backend.dt)*1e6,
                                   delay_ticks=ticks),echo(1,2,delay_ticks=ticks)))
        for k in (16,64):
            for pair in (EDGES[:2],EDGES[2:]):
                for mode in ('serial','parallel'):
                    specs.append((dict(mode=mode,edges=list(pair),cz_per_edge=k,idle_us=0.),echo(2,k,mode)))
        assert len(specs)==40
        selected=[]
        for i,(meta,qc) in enumerate(specs):
            layout=[q for edge in meta['edges'] for q in edge]
            isa=generate_preset_pass_manager(backend=backend,optimization_level=1,initial_layout=layout,
                                             seed_transpiler=2120).run(qc)
            active={isa.find_bit(q).index for inst in isa.data if inst.operation.name!='barrier' for q in inst.qubits}
            assert active==set(layout),(i,active,layout)
            two=sum(len(inst.qubits)==2 and inst.operation.name!='barrier' for inst in isa.data)
            assert two==meta['cz_per_edge']*len(meta['edges']) and two<=128 and isa.depth()<=1600,(i,two,isa.depth())
            if meta['mode']=='idle':
                delays=[inst for inst in isa.data if inst.operation.name=='delay']
                assert delays and all(inst.operation.duration==meta['delay_ticks'] for inst in delays),(i,'delay mismatch')
            loss=0.;missing=0
            for instr in isa.data:
                op=instr.operation.name
                if op in ('barrier','delay'):continue
                qargs=tuple(isa.find_bit(q).index for q in instr.qubits)
                try:
                    p=backend.target[op][qargs];e=p.error if p else None
                    if e is None or not 0<=float(e)<1:missing+=1
                    else:loss-=math.log1p(-float(e))
                except (KeyError,TypeError,AttributeError,ValueError):missing+=1
            meta.update(name=f'c{i:02d}_{meta["mode"]}',native_twoq=two,depth=isa.depth(),
                        error_proxy=loss,missing_error_properties=missing)
            with (OUT/f'{meta["name"]}.qpy').open('wb') as f:qpy.dump(isa,f)
            selected.append((meta,isa))
        d['preflight']=[m for m,_ in selected]
        d['circuit_sha256']={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in OUT.glob('*.qpy')}
        save(d);log(dict(event='preflight',circuits=d['preflight']))
        sampler=SamplerV2(mode=backend,options={'max_execution_time':CAP_SECONDS})
        proof=assert_open_plan_submission(service,backend);assert proof['open_plan_verified']
        d.update(status='SUBMISSION_ATTEMPT',final_open_plan_proof=True);save(d)
    except Exception as exc:
        msg='Preflight failed: '+type(exc).__name__
        if isinstance(exc,AssertionError):msg+=' '+str(exc)[:200]
        return block(d,msg)
    try:
        job=sampler.run([isa for _,isa in selected],shots=SHOTS)
        d.update(status='SUBMITTED_REAL_QPU',submission_performed=True,job_id=job.job_id())
        save(d);log(dict(event='REAL_QPU_SUBMITTED',backend=d['backend'],job_id=d['job_id'],circuits=len(selected)))
    except Exception as exc:
        d.update(status='SUBMISSION_UNCONFIRMED_NO_RETRY',error_type=type(exc).__name__)
        save(d);log(d);return 1
    try:
        result=job.result(timeout=600);assert len(result)==len(selected)
        for (meta,_),pub in zip(selected,result):
            counts=pub.data.c.get_counts()
            d['measurements'].append(dict(**meta,shots=SHOTS,counts=counts,**metrics(counts,2*len(meta['edges']))))
        d.update(status='MEASURED_REAL_QPU');save(d);log(d)
    except Exception as exc:
        d.update(status='SUBMITTED_RESULT_PENDING_OR_ERROR',error_type=type(exc).__name__)
        save(d);log(dict(event='REAL_QPU_RECEIPT',job_id=d['job_id'],status=d['status'],error_type=d['error_type']))
    return 0

if __name__=='__main__':raise SystemExit(main())
