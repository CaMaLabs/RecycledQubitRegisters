"""Bounded generic empirical CZ-edge coherence survey on IBM Fez.
No factor search or factor-specific circuit synthesis. No adaptive QPU retries.
"""
import json,os,math,hashlib
from datetime import datetime,timezone
from pathlib import Path
from qiskit import QuantumCircuit,qpy
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission

OUT=Path('results/real_qpu/fez_empirical_coherence_map')
SHOTS=128
CAP_SECONDS=30
ARMS=('readout_00','readout_11','bell_ZZ','bell_XX','bell_YY','echo_4')

def write(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,indent=2,default=str)+'\n')
def log(d):print(json.dumps(d,default=str),flush=True)
def block(d,reason):
    d.update(status='PREFLIGHT_BLOCKED',reason=reason);write(d);log(d);return 1

def make(arm):
    qc=QuantumCircuit(2,2,name=arm)
    if arm=='readout_11':qc.x([0,1])
    elif arm.startswith('bell'):
        qc.h(0);qc.cx(0,1);qc.barrier()
        if arm=='bell_XX':qc.h([0,1])
        elif arm=='bell_YY':
            qc.sdg([0,1]);qc.h([0,1])
    elif arm=='echo_4':
        for _ in range(4):
            qc.h(0);qc.cx(0,1);qc.barrier()
            qc.cx(0,1);qc.h(0);qc.barrier()
    qc.measure([0,1],[0,1])
    return qc

def select_edges(backend):
    # Deterministic, unweighted topology sample, one edge per disjoint
    # physical-index band. No published error or outcome used for selection.
    all_edges=sorted({tuple(sorted(q)) for q in backend.target['cz'] if q is not None and len(q)==2})
    bands=((0,50),(50,90),(90,120),(120,156))
    selected=[]
    for lo,hi in bands:
        choices=[q for q in all_edges if lo<=q[0]<hi and lo<=q[1]<hi]
        if not choices:raise ValueError('Empty physical edge band')
        selected.append(choices[len(choices)//2])
    return selected

def calibrated_loss(backend,isa):
    loss=0.;missing=0
    for inst in isa.data:
        op=inst.operation.name
        if op in ('barrier','delay'):continue
        qs=tuple(isa.find_bit(q).index for q in inst.qubits)
        try:
            p=backend.target[op][qs]
            e=p.error if p else None
            if e is None or not 0<=float(e)<1:missing+=1
            else:loss-=math.log1p(-float(e))
        except (KeyError,TypeError,AttributeError,ValueError):missing+=1
    return loss,missing

def report_counts(arm,counts):
    total=sum(counts.values());assert total==SHOTS
    even=counts.get('00',0)+counts.get('11',0)
    if arm.startswith('bell'):
        v=2*even/total-1
        return dict(correlation=v,standard_error=math.sqrt(max(0.,1-v*v)/total))
    target='11' if arm=='readout_11' else '00'
    p=counts.get(target,0)/total
    return dict(success_probability=p,standard_error=math.sqrt(p*(1-p)/total))

def main():
    d=dict(experiment='Fez_empirical_generic_coherence_map',research_lead='Chase Lunsford / CaMaLabs',
           utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),
           workflow_run=os.getenv('GITHUB_RUN_ID'),status='PREFLIGHT_PENDING',
           paid_runtime_authorized=False,shots_per_circuit=SHOTS,max_jobs=1,
           max_execution_time_seconds=CAP_SECONDS,max_circuits=24,submission_performed=False,
           job_id=None,simulator_fallback=False,measurements=[])
    write(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return block(d,'No automatic resubmission.')
    token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
    if not token:return block(d,'IBM credential unavailable.')
    opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
    instance=os.getenv('IBM_QUANTUM_INSTANCE','').strip()
    if instance:opts['instance']=instance
    try:
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service)
        backend=service.backend('ibm_fez')
        if backend.configuration().simulator is not False or not backend.status().operational:
            return block(d,'Physical operational Fez not verified.')
        assert_open_plan_submission(service,backend)
        props=backend.properties()
        d.update(backend=backend.name,backend_qubits=backend.num_qubits,verified_plan='open',
                 calibration_timestamp=getattr(props,'last_update_date',None))
        if props is not None:(OUT/'calibration.json').write_text(json.dumps(props.to_dict(),default=str,indent=2))
        edges=select_edges(backend);d['edges']=edges
        selected=[];stats=[]
        # Interleave arms by condition across all edges, rather than
        # grouping all conditions from one region in sequence.
        for arm in ARMS:
            for edge in edges:
                logical=make(arm)
                isa=generate_preset_pass_manager(backend=backend,optimization_level=1,
                    initial_layout=list(edge),seed_transpiler=2120).run(logical)
                active={isa.find_bit(q).index for i in isa.data if i.operation.name!='barrier' for q in i.qubits}
                assert active==set(edge),(edge,active)
                two=sum(len(i.qubits)==2 and i.operation.name!='barrier' for i in isa.data)
                expected=8 if arm=='echo_4' else 1 if arm.startswith('bell') else 0
                assert two==expected and isa.depth()<=100,(arm,edge,two,isa.depth())
                loss,missing=calibrated_loss(backend,isa)
                name=f'e{edge[0]}_{edge[1]}_{arm}'
                stat=dict(name=name,edge=edge,arm=arm,native_twoq=two,depth=isa.depth(),
                         error_proxy=loss,missing_error_properties=missing,ops=dict(isa.count_ops()))
                stats.append(stat);selected.append((stat,isa))
                with (OUT/f'{name}.qpy').open('wb') as f:qpy.dump(isa,f)
        assert len(selected)==24
        d['preflight']=stats
        d['circuit_sha256']={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in OUT.glob('*.qpy')}
        write(d);log(dict(event='preflight',edges=edges,circuits=stats))
        sampler=SamplerV2(mode=backend,options={'max_execution_time':CAP_SECONDS})
        proof=assert_open_plan_submission(service,backend)
        assert proof['open_plan_verified']
        d.update(status='SUBMISSION_ATTEMPT',final_open_plan_proof=True);write(d)
    except Exception as e:
        return block(d,'Preflight failed: '+type(e).__name__+' '+str(e)[:160] if isinstance(e,AssertionError) else 'Preflight failed: '+type(e).__name__)
    try:
        job=sampler.run([isa for _,isa in selected],shots=SHOTS)
        d.update(status='SUBMITTED_REAL_QPU',submission_performed=True,job_id=job.job_id())
        write(d);log(dict(event='REAL_QPU_SUBMITTED',backend=d['backend'],job_id=d['job_id'],circuits=len(selected)))
    except Exception as e:
        d.update(status='SUBMISSION_UNCONFIRMED_NO_RETRY',error_type=type(e).__name__)
        write(d);log(d);return 1
    try:
        result=job.result(timeout=600);assert len(result)==len(selected)
        for (stat,isa),pub in zip(selected,result):
            counts=pub.data.c.get_counts()
            d['measurements'].append(dict(**stat,shots=SHOTS,counts=counts,**report_counts(stat['arm'],counts)))
        summary=[]
        for edge in edges:
            m={r['arm']:r for r in d['measurements'] if tuple(r['edge'])==edge}
            zz,xx,yy=[m[x]['correlation'] for x in ('bell_ZZ','bell_XX','bell_YY')]
            f=(1+zz+xx-yy)/4
            se=math.sqrt(sum(m[x]['standard_error']**2 for x in ('bell_ZZ','bell_XX','bell_YY')))/4
            summary.append(dict(edge=edge,bell_fidelity_raw=f,bell_fidelity_standard_error=se,
                zz=zz,xx=xx,yy=yy,readout_00=m['readout_00']['success_probability'],
                readout_11=m['readout_11']['success_probability'],echo_4=m['echo_4']['success_probability'],
                echo_4_error_proxy=m['echo_4']['error_proxy'],
                bell_mean_error_proxy=sum(m[x]['error_proxy'] for x in ('bell_ZZ','bell_XX','bell_YY'))/3))
        d.update(status='MEASURED_REAL_QPU',edge_summary=summary);write(d);log(d)
    except Exception as e:
        d.update(status='SUBMITTED_RESULT_PENDING_OR_ERROR',error_type=type(e).__name__);write(d)
        log(dict(event='REAL_QPU_RECEIPT',job_id=d['job_id'],status=d['status'],error_type=d['error_type']))
    return 0

if __name__=='__main__':raise SystemExit(main())
