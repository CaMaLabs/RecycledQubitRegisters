"""Matched existing small CCI preparations with DD off and on.
Two guarded Open Plan jobs, same transpiled circuits, no new factoring algorithm.
"""
import json,os
from datetime import datetime,timezone
from pathlib import Path
from collections import Counter
import numpy as np
from qiskit import QuantumCircuit,qpy
from qiskit.quantum_info import Statevector
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from qrr_coherent_carry_conditioned_factors import build
from ibm_runtime_guard import assert_open_plan_submission
from qrr_hardware_provenance import snapshot,attach,sha256

OUT=Path('results/real_qpu/cci_dd_provenance')
SHOTS=256;CAP=15
MAX_DEPTH=2000;MAX_TWOQ=800
def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')
def log(d):print(json.dumps(d,default=str),flush=True)
def block(d,reason):
    d.update(status='PREFLIGHT_BLOCKED',reason=reason);save(d);log(d);return 1

def ideal(qc,N,w):
    p=Statevector.from_instruction(qc.remove_final_measurements(inplace=False)).probabilities()
    if N is None:return dict(positive_xx_parity=1.)
    n=w-1;x=np.arange(len(p));m=(1<<n)-1
    a=1+2*(x&m);b=1+2*((x>>n)&m)
    return dict(success_probability=float(p[a*b==N].sum()),
                low_constraint_probability=float(p[a*b%(1<<w)==N%(1<<w)].sum()))

def witness(backend):
    # Generic Bell idle witness from empirical survey; DD applied by Runtime.
    ticks=round(10e-6/float(backend.dt)/16)*16
    qc=QuantumCircuit(2,2)
    qc.h(0);qc.cx(0,1);qc.barrier()
    qc.delay(ticks,[0,1],unit='dt');qc.barrier()
    qc.h([0,1]);qc.measure([0,1],[0,1])
    return qc

def outcomes(meta,pub):
    N,w=meta['N'],meta['width']
    if N is None:
        counts=pub.data.c.get_counts();assert sum(counts.values())==SHOTS
        return dict(shots=SHOTS,counts=counts,positive_xx_parity=(counts.get('00',0)+counts.get('11',0))/SHOTS)
    p=pub.data.p_readout.get_bitstrings();q=pub.data.q_readout.get_bitstrings()
    assert len(p)==len(q)==SHOTS
    c=Counter((1+2*int(a,2),1+2*int(b,2)) for a,b in zip(p,q))
    return dict(shots=SHOTS,joint_counts={f'{a}x{b}':v for (a,b),v in c.items()},
        success_probability=sum(v for (a,b),v in c.items() if a*b==N)/SHOTS,
        low_constraint_probability=sum(v for (a,b),v in c.items() if a*b%(1<<w)==N%(1<<w))/SHOTS)

def main():
    d=dict(experiment='CCI_existing_preparation_matched_DD_hardware',research_lead='Chase Lunsford / CaMaLabs',
           utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
           status='PREFLIGHT_PENDING',paid_runtime_authorized=False,shots_per_circuit=SHOTS,
           max_jobs=2,max_execution_time_seconds_per_job=CAP,aggregate_requested_cap_seconds=2*CAP,
           max_native_twoq=MAX_TWOQ,max_depth=MAX_DEPTH,simulator_fallback=False,jobs=[])
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return block(d,'No automatic repeats.')
    token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
    if not token:return block(d,'Missing IBM credential.')
    options=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
    inst=os.getenv('IBM_QUANTUM_INSTANCE','').strip()
    if inst:options['instance']=inst
    try:
        service=QiskitRuntimeService(**options);assert_open_plan_submission(service)
        backend=service.backend('ibm_fez')
        if backend.configuration().simulator is not False or not backend.status().operational:
            return block(d,'Physical operational Fez not verified.')
        assert_open_plan_submission(service,backend)
        d.update(backend=backend.name,verified_plan='open')
        prov=snapshot(backend,OUT,'compile');d['compile_calibration']=prov
        specs=[('cci_143_preparation',143,4,build(143,4,0),None),
               ('cci_209_preparation',209,5,build(209,5,0),None),
               ('bell_10us_control',None,None,witness(backend),[136,143])]
        selected=[];d['preflight']=[]
        for name,N,w,logical,layout in specs:
            target=ideal(logical,N,w)
            attach(logical,prov)
            pm=generate_preset_pass_manager(backend=backend,optimization_level=2,
                seed_transpiler=2075,initial_layout=layout)
            isa=attach(pm.run(logical),prov)
            two=sum(len(i.qubits)==2 and i.operation.name!='barrier' for i in isa.data)
            meta=dict(name=name,N=N,width=w,ideal=target,native_twoq=two,depth=isa.depth(),
                physical_layout=list(isa.layout.initial_index_layout(filter_ancillas=True)),
                eligible=two<=MAX_TWOQ and isa.depth()<=MAX_DEPTH,calibration_sha256=prov['calibration_sha256'])
            d['preflight'].append(meta)
            if not meta['eligible']:continue
            for label,c in [('logical',logical),('native',isa)]:
                path=OUT/f'{name}_{label}.qpy'
                with path.open('wb') as f:qpy.dump(c,f)
            selected.append((meta,isa))
        if not any(m['N'] is not None for m,_ in selected):return block(d,'No CCI preparation fits caps.')
        d['circuit_sha256']={p.name:sha256(p) for p in OUT.glob('*.qpy')}
        save(d);log(dict(event='preflight',circuits=d['preflight']))
    except Exception as e:return block(d,'Preflight failed: '+type(e).__name__)
    pending=[]
    # Single attempt per arm; guard immediately before each submission.
    for label,dd in [('dd_off',False),('dd_XX',True)]:
        rec=dict(arm=label,dd_enabled=dd,status='PREFLIGHT_PENDING',job_id=None)
        d['jobs'].append(rec)
        try:
            rec['calibration']=snapshot(backend,OUT,label)
            sampler=SamplerV2(mode=backend,options={
                'max_execution_time':CAP,
                'dynamical_decoupling':dict(enable=dd,sequence_type='XX',scheduling_method='alap'),
                'twirling':dict(enable_gates=False,enable_measure=False)})
            assert assert_open_plan_submission(service,backend)['open_plan_verified']
            rec.update(status='SUBMISSION_ATTEMPT',final_open_plan_proof=True);save(d)
        except Exception as e:
            rec.update(status='PREFLIGHT_BLOCKED',reason=type(e).__name__);save(d);break
        try:
            job=sampler.run([isa for _,isa in selected],shots=SHOTS)
            rec.update(status='SUBMITTED_REAL_QPU',job_id=job.job_id());save(d)
            pending.append((rec,job))
            log(dict(event='REAL_QPU_SUBMITTED',arm=label,job_id=rec['job_id'],backend=backend.name))
        except Exception as e:
            rec.update(status='SUBMISSION_UNCONFIRMED_NO_RETRY',reason=type(e).__name__);save(d);break
    for rec,job in pending:
        try:
            result=job.result(timeout=600);assert len(result)==len(selected)
            rec['measurements']=[dict(**m,**outcomes(m,pub)) for (m,_),pub in zip(selected,result)]
            rec['status']='MEASURED_REAL_QPU'
            try:rec['usage']=job.metrics().get('usage')
            except Exception as e:rec['usage_error']=type(e).__name__
        except Exception as e:rec.update(status='SUBMITTED_RESULT_PENDING_OR_ERROR',reason=type(e).__name__)
        save(d)
    d['status']='MEASURED_MATCHED_REAL_QPU' if len(d['jobs'])==2 and all(r['status']=='MEASURED_REAL_QPU' for r in d['jobs']) else 'PARTIAL_OR_PENDING'
    save(d);log(d)
    return 0 if pending else 1

if __name__=='__main__':raise SystemExit(main())
