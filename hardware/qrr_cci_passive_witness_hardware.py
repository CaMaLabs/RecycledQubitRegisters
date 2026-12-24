"""Fez passive isolated witness: matched physical Ramsey/Bell phase correction.
One guarded Open Plan job; no simulator fallback, no automatic retry.
A two-qubit Bell register is a phase-sensitive proxy, not factoring arithmetic.
"""
import os,json,math
from pathlib import Path
from collections import deque
from datetime import datetime,timezone
from qiskit import QuantumCircuit,QuantumRegister,ClassicalRegister,qpy
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission
from qrr_hardware_provenance import snapshot,attach,sha256

OUT=Path('results/real_qpu/cci_passive_witness')
SHOTS=256
CAP=30
ANGLE=.33

def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')
def block(d,reason):
    d.update(status='PREFLIGHT_BLOCKED',reason=reason);save(d);print(json.dumps(d,default=str),flush=True);return 1

def layouts(backend):
    adj={i:set() for i in range(backend.num_qubits)}
    for i,j in backend.coupling_map.get_edges():adj[i].add(j);adj[j].add(i)
    a,b=136,143
    if b not in adj[a]:raise ValueError('Pinned Bell pair no longer adjacent')
    near=sorted((adj[a]|adj[b])-{a,b})[0]
    dist={a:0,b:0};q=deque([a,b])
    while q:
        i=q.popleft()
        for j in adj[i]:
            if j not in dist:dist[j]=dist[i]+1;q.append(j)
    far=max((i for i in dist if i not in (a,b,near)),key=lambda i:(dist[i],-i))
    return [a,b,near],[a,b,far],dist[near],dist[far]

def circuit(ticks,phase,correction):
    q=QuantumRegister(3,'q');w=ClassicalRegister(1,'w');d=ClassicalRegister(2,'d')
    c=QuantumCircuit(q,w,d)
    c.h(q[0]);c.cx(q[0],q[1]);c.rz(phase,q[0])
    c.h(q[2]);c.barrier()
    c.delay(ticks,q,unit='dt');c.barrier()
    # Local witness is not touched between preparation and readout.
    c.sdg(q[2]);c.h(q[2]);c.measure(q[2],w[0]);c.barrier()
    if correction:
        with c.if_test((w,1)) as otherwise:c.rz(ANGLE,q[0])
        with otherwise:c.rz(-ANGLE,q[0])
    c.barrier();c.rz(-phase,q[0]);c.h(q[0]);c.h(q[1]);c.measure(q[:2],d)
    return c

def read(pub):
    ws=pub.data.w.get_bitstrings();ds=pub.data.d.get_bitstrings()
    assert len(ws)==len(ds)==SHOTS
    good=[s in ('00','11') for s in ds]
    joint={f'{w}:{x}':sum(a==w and b==x for a,b in zip(ws,ds)) for w in ('0','1') for x in ('00','01','10','11')}
    return dict(positive_xx_parity=sum(good)/SHOTS,witness_one=ws.count('1')/SHOTS,joint_counts=joint,
                parity_given_witness={w:sum(g for a,g in zip(ws,good) if a==w)/ws.count(w) if ws.count(w) else None for w in ('0','1')})

def main():
    d=dict(experiment='CCI_passive_local_Ramsey_witness',research_lead='Chase Lunsford / CaMaLabs',
           utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
           status='PREFLIGHT_PENDING',paid_runtime_authorized=False,max_jobs=1,shots_per_circuit=SHOTS,
           max_execution_time_seconds=CAP,simulator_fallback=False,correction_angle_radians=ANGLE,
           correction_rule='Y positive -> -0.33 rad; Y negative -> +0.33 rad; fixed before experiment',
           no_intentional_witness_entanglement=True,no_postselection=True)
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
        near,far,nd,fd=layouts(backend);d.update(backend=backend.name,verified_plan='open',near=near,far=far,graph_distances=[nd,fd])
        prov=snapshot(backend,OUT,'compile');d['calibration']=prov
        circuits=[];metadata=[]
        ticks=round(10e-6/float(backend.dt)/16)*16
        for label,layout in [('near',near),('far',far)]:
            for phase in (0.,math.pi/2):
                for correction in (False,True):
                    name=f'{label}_phase{int(phase>0)}_correction{int(correction)}'
                    logical=attach(circuit(ticks,phase,correction),prov)
                    isa=attach(generate_preset_pass_manager(backend=backend,optimization_level=1,initial_layout=layout,seed_transpiler=2075).run(logical),prov)
                    two=sum(len(i.qubits)==2 and i.operation.name!='barrier' for i in isa.data)
                    # No two-qubit gate can intentionally interact with the witness.
                    for i in isa.data:
                        if len(i.qubits)==2 and i.operation.name!='barrier':
                            assert layout[2] not in [isa.find_bit(q).index for q in i.qubits]
                    assert two<=4 and isa.depth()<=100
                    if correction:assert any(i.operation.name=='if_else' for i in isa.data)
                    m=dict(name=name,layout=layout,phase=phase,correction=correction,native_twoq=two,depth=isa.depth())
                    metadata.append(m);circuits.append(isa)
                    for kind,qc in [('logical',logical),('native',isa)]:
                        with (OUT/f'{name}_{kind}.qpy').open('wb') as f:qpy.dump(qc,f)
        d['preflight']=metadata;d['circuit_sha256']={p.name:sha256(p) for p in OUT.glob('*.qpy')};save(d)
        sampler=SamplerV2(mode=backend,options={'max_execution_time':CAP,'dynamical_decoupling':{'enable':False},'twirling':{'enable_gates':False,'enable_measure':False}})
        assert assert_open_plan_submission(service,backend)['open_plan_verified']
        d.update(status='SUBMISSION_ATTEMPT',final_open_plan_proof=True);save(d)
    except Exception as e:return block(d,'Preflight: '+type(e).__name__)
    try:
        job=sampler.run(circuits,shots=SHOTS);d.update(status='SUBMITTED_REAL_QPU',job_id=job.job_id());save(d)
        print(json.dumps(dict(status=d['status'],job_id=d['job_id'],backend=backend.name)),flush=True)
    except Exception as e:
        d.update(status='SUBMISSION_UNCONFIRMED_NO_RETRY',reason=type(e).__name__);save(d);return 1
    try:
        result=job.result(timeout=600);assert len(result)==len(circuits)
        d['results']=[dict(**m,**read(p)) for m,p in zip(metadata,result)]
        d['status']='MEASURED_REAL_QPU'
        try:d['usage']=job.metrics().get('usage')
        except Exception:pass
    except Exception as e:d.update(status='SUBMITTED_RESULT_PENDING_OR_ERROR',reason=type(e).__name__)
    save(d);print(json.dumps(d,default=str),flush=True);return 0
if __name__=='__main__':raise SystemExit(main())
