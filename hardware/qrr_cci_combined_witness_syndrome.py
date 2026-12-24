"""Matched passive witness + active phase-flip repetition syndrome on Fez.
One bounded Open Plan job. Logical X-basis memory proxy, not factor recovery.
"""
import os,json
from collections import deque,Counter
from pathlib import Path
from datetime import datetime,timezone
from qiskit import QuantumCircuit,QuantumRegister,ClassicalRegister,qpy
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission
from qrr_hardware_provenance import snapshot,attach,sha256
OUT=Path('results/real_qpu/cci_combined_witness_syndrome')
SHOTS=256;CAP=30;ANGLE=.33

def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')
def block(d,reason):
    d.update(status='PREFLIGHT_BLOCKED',reason=reason);save(d);print(json.dumps(d,default=str),flush=True);return 1

def layout(backend):
    g={i:set() for i in range(backend.num_qubits)}
    for i,j in backend.coupling_map.get_edges():g[i].add(j);g[j].add(i)
    candidates=[]
    for s in g:
        if len(g[s])!=3:continue
        data=sorted(g[s])
        for w in sorted(set().union(*(g[i] for i in data))-{s,*data}):
            candidates.append((-(len(set(data+[s])&{136,143})),abs(s-143),s,w,data))
    if not candidates:raise ValueError('No local degree-three syndrome star')
    _,_,s,w,data=min(candidates)
    return data+[s,w]

def circuit(ticks,bit,arm):
    q=QuantumRegister(5,'q');w=ClassicalRegister(1,'w');d=ClassicalRegister(3,'d')
    s0=ClassicalRegister(2,'s0');s1=ClassicalRegister(2,'s1')
    c=QuantumCircuit(q,w,d,s0,s1)
    c.h(q[:3])
    if bit:c.z(q[:3])
    c.h(q[4]);c.barrier()
    extract=arm in ('extract_only','active','combined')
    active=arm in ('active','combined')
    passive=arm in ('passive','combined')
    for synd in (s0,s1):
        if ticks:c.delay(ticks,q,unit='dt')
        c.barrier()
        if extract:
            for k,(a,b) in enumerate(((0,1),(1,2))):
                c.h(q[3]);c.cx(q[3],q[a]);c.cx(q[3],q[b]);c.h(q[3])
                c.measure(q[3],synd[k]);c.reset(q[3])
            if active:
                for val,i in ((1,0),(3,1),(2,2)):
                    with c.if_test((synd,val)):c.z(q[i])
        c.barrier()
    c.sdg(q[4]);c.h(q[4]);c.measure(q[4],w[0]);c.barrier()
    if passive:
        with c.if_test((w,1)) as otherwise:c.rz(ANGLE,q[:3])
        with otherwise:c.rz(-ANGLE,q[:3])
    c.barrier();c.h(q[:3]);c.measure(q[:3],d)
    return c

def bell(ticks,axis,mid):
    q=QuantumRegister(3,'q');w=ClassicalRegister(1,'w');d=ClassicalRegister(2,'d')
    c=QuantumCircuit(q,w,d)
    c.h(q[0]);c.cx(q[0],q[1]);c.h(q[2]);c.barrier()
    if ticks:c.delay(ticks,q,unit='dt')
    c.barrier()
    c.sdg(q[2]);c.h(q[2])
    if mid:c.measure(q[2],w[0]);c.barrier()
    if axis=='YX':c.sdg(q[0])
    c.h(q[:2]);c.measure(q[:2],d)
    if not mid:c.measure(q[2],w[0])
    return c

def read(pub,meta):
    ws=pub.data.w.get_bitstrings();ds=pub.data.d.get_bitstrings()
    assert len(ws)==len(ds)==SHOTS
    if meta['arm']=='bell_tomography':
        good=[s in ('00','11') for s in ds]
        return dict(parity=sum(good)/SHOTS,expectation=2*sum(good)/SHOTS-1,witness_one=ws.count('1')/SHOTS,
                    joint_counts=dict(Counter(f'{w}:{s}' for w,s in zip(ws,ds))))
    bit=meta['logical_bit'];good=[int(s.count('1')>=2)==bit for s in ds]
    allgood=[s==str(bit)*3 for s in ds]
    counts=Counter(f'{w}:{s}' for w,s in zip(ws,ds))
    rec=dict(logical_majority_success=sum(good)/SHOTS,all_three_correct=sum(allgood)/SHOTS,
        bit_success=[sum(int(s[2-i])==bit for s in ds)/SHOTS for i in range(3)],
        witness_one=ws.count('1')/SHOTS,joint_counts=dict(counts),
        success_given_witness={w:sum(g for a,g in zip(ws,good) if a==w)/ws.count(w) if ws.count(w) else None for w in ('0','1')})
    if meta['arm'] in ('extract_only','active','combined'):
        rec['syndrome_counts']=[getattr(pub.data,s).get_counts() for s in ('s0','s1')]
    return rec

def main():
    d=dict(experiment='CCI_combined_passive_phase_reference_active_syndrome',research_lead='Chase Lunsford / CaMaLabs',
           utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
           status='PREFLIGHT_PENDING',paid_runtime_authorized=False,max_jobs=1,shots_per_circuit=SHOTS,
           max_execution_time_seconds=CAP,simulator_fallback=False,correction_angle_radians=ANGLE,
           no_intentional_witness_entanglement=True,no_postselection=True,scope='X-basis repetition memory, not factoring')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return block(d,'No automatic retries')
    token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
    if not token:return block(d,'Missing IBM credential')
    opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
    inst=os.getenv('IBM_QUANTUM_INSTANCE','').strip()
    if inst:opts['instance']=inst
    try:
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service)
        backend=service.backend('ibm_fez')
        if backend.configuration().simulator is not False or not backend.status().operational:return block(d,'Physical Fez unavailable')
        assert_open_plan_submission(service,backend)
        physical=layout(backend);d.update(backend=backend.name,verified_plan='open',physical_layout=physical)
        prov=snapshot(backend,OUT,'compile');d['calibration']=prov
        ticks=round(5e-6/float(backend.dt)/16)*16
        circuits=[];metadata=[]
        specs=[('zero_delay',0),('baseline',ticks),('passive',ticks),('extract_only',ticks),('active',ticks),('combined',ticks)]
        # Interleave logical states and arms; fixed layout for all.
        for arm,t in specs:
            for bit in (0,1):
                name=f'{arm}_bit{bit}'
                logical=attach(circuit(t,bit,arm),prov)
                isa=attach(generate_preset_pass_manager(backend=backend,optimization_level=1,initial_layout=physical,seed_transpiler=2075).run(logical),prov)
                two=sum(len(i.qubits)==2 and i.operation.name!='barrier' for i in isa.data)
                for i in isa.data:
                    if len(i.qubits)==2 and i.operation.name!='barrier':
                        assert physical[4] not in [isa.find_bit(q).index for q in i.qubits]
                assert two<=16 and isa.depth()<=200
                if arm in ('active','passive','combined'):assert any(i.operation.name=='if_else' for i in isa.data)
                m=dict(name=name,arm=arm,logical_bit=bit,delay_ticks_per_cycle=t,native_twoq=two,depth=isa.depth())
                metadata.append(m);circuits.append(isa)
                for label,qc in [('logical',logical),('native',isa)]:
                    with (OUT/f'{name}_{label}.qpy').open('wb') as f:qpy.dump(qc,f)
        for t in (0,ticks,2*ticks):
            for axis in ('XX','YX'):
                for mid in ([False,True] if t==2*ticks else [False]):
                    name=f'bell_{t}_{axis}_mid{int(mid)}'
                    logical=attach(bell(t,axis,mid),prov)
                    isa=attach(generate_preset_pass_manager(backend=backend,optimization_level=1,initial_layout=[136,143,123],seed_transpiler=2075).run(logical),prov)
                    two=sum(len(i.qubits)==2 and i.operation.name!='barrier' for i in isa.data)
                    assert two<=4 and isa.depth()<=100
                    metadata.append(dict(name=name,arm='bell_tomography',ticks=t,axis=axis,mid_witness=mid,native_twoq=two,depth=isa.depth()))
                    circuits.append(isa)
                    for label,qc in [('logical',logical),('native',isa)]:
                        with (OUT/f'{name}_{label}.qpy').open('wb') as f:qpy.dump(qc,f)
        d['preflight']=metadata;d['circuit_sha256']={p.name:sha256(p) for p in OUT.glob('*.qpy')};save(d)
        sampler=SamplerV2(mode=backend,options={'max_execution_time':CAP,'dynamical_decoupling':{'enable':False},'twirling':{'enable_gates':False,'enable_measure':False}})
        assert assert_open_plan_submission(service,backend)['open_plan_verified']
        d.update(status='SUBMISSION_ATTEMPT',final_open_plan_proof=True);save(d)
    except Exception as e:return block(d,'Preflight: '+type(e).__name__+': '+str(e)[:300])
    try:
        job=sampler.run(circuits,shots=SHOTS);d.update(status='SUBMITTED_REAL_QPU',job_id=job.job_id());save(d)
        print(json.dumps(dict(status=d['status'],job_id=d['job_id'])),flush=True)
    except Exception as e:
        d.update(status='SUBMISSION_UNCONFIRMED_NO_RETRY',reason=type(e).__name__);save(d);return 1
    try:
        result=job.result(timeout=600);assert len(result)==len(circuits)
        d['results']=[dict(**m,**read(p,m)) for m,p in zip(metadata,result)]
        d['status']='MEASURED_REAL_QPU'
        try:d['usage']=job.metrics().get('usage')
        except Exception:pass
    except Exception as e:d.update(status='SUBMITTED_RESULT_PENDING_OR_ERROR',reason=type(e).__name__)
    save(d);print(json.dumps(d,default=str),flush=True);return 0
if __name__=='__main__':raise SystemExit(main())
