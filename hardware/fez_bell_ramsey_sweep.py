"""Generic Bell-phase delay sweep and spin-echo control, fixed Fez edges.
No factor-specific operations or adaptive QPU retries.
"""
import os,json,math,hashlib
from pathlib import Path
from datetime import datetime,timezone
from qiskit import QuantumCircuit,qpy
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission

OUT=Path('results/real_qpu/fez_bell_ramsey_sweep')
SHOTS=128
CAP=30
EDGES=((23,24),(136,143))
DELAYS=(0.,1.,2.,3.,4.,5.,6.,8.,10.,15.,30.)
ECHO_DELAYS=(2.,5.,8.,10.,30.)
ZZ_DELAYS=(0.,10.,30.)
def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')
def log(d):print(json.dumps(d,default=str),flush=True)
def block(d,msg):
    d.update(status='PREFLIGHT_BLOCKED',reason=msg);save(d);log(d);return 1
def make(ticks,echo,basis):
    qc=QuantumCircuit(2,2);qc.h(0);qc.cx(0,1);qc.barrier()
    if ticks:
        if echo:
            assert ticks%32==0
            qc.delay(ticks//2,[0,1],unit='dt');qc.barrier()
            qc.x([0,1]);qc.barrier()
            qc.delay(ticks//2,[0,1],unit='dt');qc.barrier()
        else:qc.delay(ticks,[0,1],unit='dt');qc.barrier()
    if basis=='XX':qc.h([0,1])
    elif basis=='XY':qc.h(0);qc.sdg(1);qc.h(1)
    qc.measure([0,1],[0,1])
    return qc
def main():
    d=dict(experiment='Fez_generic_Bell_Ramsey_sweep',research_lead='Chase Lunsford / CaMaLabs',
           utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),
           workflow_run=os.getenv('GITHUB_RUN_ID'),status='PREFLIGHT_PENDING',
           paid_runtime_authorized=False,shots_per_circuit=SHOTS,max_jobs=1,max_circuits=70,
           max_execution_time_seconds=CAP,submission_performed=False,job_id=None,
           simulator_fallback=False,measurements=[])
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return block(d,'No automatic resubmission.')
    token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
    if not token:return block(d,'Missing IBM credential.')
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
        d.update(backend=backend.name,verified_plan='open',dt=backend.dt,
                 calibration_timestamp=getattr(props,'last_update_date',None),edges=EDGES)
        if props is not None:(OUT/'calibration.json').write_text(json.dumps(props.to_dict(),default=str,indent=2))
        configs=[]
        for us in DELAYS:
            for e in EDGES:
                for basis in ('XX','XY'):configs.append((e,us,False,basis))
        for us in ECHO_DELAYS:
            for e in EDGES:
                for basis in ('XX','XY'):configs.append((e,us,True,basis))
        for us in ZZ_DELAYS:
            for e in EDGES:configs.append((e,us,False,'ZZ'))
        assert len(configs)==70
        selected=[]
        for i,(edge,us,echo,basis) in enumerate(configs):
            ticks=round(us*1e-6/float(backend.dt)/32)*32
            qc=make(ticks,echo,basis)
            isa=generate_preset_pass_manager(backend=backend,optimization_level=1,initial_layout=list(edge),
                                             seed_transpiler=2120).run(qc)
            active={isa.find_bit(q).index for inst in isa.data if inst.operation.name!='barrier' for q in inst.qubits}
            assert active==set(edge)
            two=sum(len(inst.qubits)==2 and inst.operation.name!='barrier' for inst in isa.data)
            assert two==1 and isa.depth()<=40
            delays=[inst for inst in isa.data if inst.operation.name=='delay']
            if ticks:
                assert len(delays)==(4 if echo else 2)
                assert all(inst.operation.duration==(ticks//2 if echo else ticks) for inst in delays)
            name=f'r{i:02d}_{basis}'
            meta=dict(name=name,edge=edge,requested_us=us,delay_us=ticks*float(backend.dt)*1e6,
                      delay_ticks=ticks,echo=echo,basis=basis,native_twoq=two,depth=isa.depth())
            selected.append((meta,isa))
            with (OUT/f'{name}.qpy').open('wb') as f:qpy.dump(isa,f)
        d['preflight']=[m for m,_ in selected]
        d['circuit_sha256']={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in OUT.glob('*.qpy')}
        save(d);log(dict(event='preflight',circuits=len(selected),edges=EDGES))
        sampler=SamplerV2(mode=backend,options={'max_execution_time':CAP})
        assert assert_open_plan_submission(service,backend)['open_plan_verified']
        d.update(status='SUBMISSION_ATTEMPT',final_open_plan_proof=True);save(d)
    except Exception as e:
        return block(d,'Preflight failed: '+type(e).__name__)
    try:
        job=sampler.run([isa for _,isa in selected],shots=SHOTS)
        d.update(status='SUBMITTED_REAL_QPU',submission_performed=True,job_id=job.job_id())
        save(d);log(dict(event='REAL_QPU_SUBMITTED',backend=d['backend'],job_id=d['job_id'],circuits=len(selected)))
    except Exception as e:
        d.update(status='SUBMISSION_UNCONFIRMED_NO_RETRY',error_type=type(e).__name__);save(d);log(d);return 1
    try:
        result=job.result(timeout=600);assert len(result)==len(selected)
        for (meta,_),pub in zip(selected,result):
            counts=pub.data.c.get_counts();assert sum(counts.values())==SHOTS
            corr=2*(counts.get('00',0)+counts.get('11',0))/SHOTS-1
            d['measurements'].append(dict(**meta,shots=SHOTS,counts=counts,correlation=corr,
                 standard_error=math.sqrt(max(0.,1-corr*corr)/SHOTS)))
        summary=[]
        for edge in EDGES:
            for echo,delays in ((False,DELAYS),(True,ECHO_DELAYS)):
                for t in delays:
                    m={r['basis']:r for r in d['measurements'] if tuple(r['edge'])==edge and r['requested_us']==t and r['echo']==echo}
                    x,y=m['XX']['correlation'],m['XY']['correlation']
                    summary.append(dict(edge=edge,echo=echo,delay_us=m['XX']['delay_us'],xx=x,xy=y,
                                        phase_rad=math.atan2(y,x),contrast=math.hypot(x,y),
                                        zz=m.get('ZZ',{}).get('correlation')))
        d.update(status='MEASURED_REAL_QPU',summary=summary)
        try:d['usage']=job.metrics().get('usage')
        except Exception as e:d['usage_error']=type(e).__name__
        save(d);log(d)
    except Exception as e:
        d.update(status='SUBMITTED_RESULT_PENDING_OR_ERROR',error_type=type(e).__name__)
        save(d);log(dict(event='REAL_QPU_RECEIPT',job_id=d['job_id'],status=d['status']))
    return 0
if __name__=='__main__':raise SystemExit(main())
