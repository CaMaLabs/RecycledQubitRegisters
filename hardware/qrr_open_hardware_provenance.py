"""One guarded, open-plan-only QPU provenance batch. No automatic retry.
Existing small CCI and generic stitched arithmetic circuits; no new algorithm.
"""
import json,os,hashlib
from pathlib import Path
from datetime import datetime,timezone
from collections import Counter
import numpy as np
from qiskit import QuantumCircuit, qpy
from qiskit.quantum_info import Statevector
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission
from qrr_coherent_carry_conditioned_factors import build
from qrr_stitched_arithmetic_audit import circuit

OUT=Path('results/real_qpu/qrr_open_hardware_provenance')
SHOTS=128
CAP_DEPTH=2000
CAP_TWOQ=800
CAP_SECONDS=30

def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,indent=2,default=str)+'\n')
def log(d):
    print(json.dumps(d,default=str),flush=True)
def blocked(d,reason):
    d.update(status='PREFLIGHT_BLOCKED',reason=reason)
    save(d);log(d)
    return 1

def echo(block):
    w=3
    n,g=circuit(w,block)
    nr,ref=circuit(w,w)
    n=max(n,nr,*(circuit(w,b)[0] for b in (1,3)))
    prep=QuantumCircuit(n+1)
    prep.h(n);prep.cx(n,0);prep.cx(n,w)
    for i in range(1,w):
        prep.h(i);prep.s(i);prep.h(w+i)
    prep.x(2*w);prep.h(2*w+1)
    def adder(gates):
        a=QuantumCircuit(n+1)
        for t in gates:
            if len(t)==2:a.cx(*t)
            else:a.ccx(*t)
        return a
    q=QuantumCircuit(n+1,n+1)
    q.compose(prep,inplace=True);q.barrier()
    q.compose(adder(g),inplace=True);q.barrier()
    q.compose(adder(ref).inverse(),inplace=True);q.barrier()
    q.compose(prep.inverse(),inplace=True);q.barrier()
    q.measure(range(n+1),range(n+1))
    return q

def ideal_metrics(name,qc):
    pr=Statevector.from_instruction(qc.remove_final_measurements(inplace=False)).probabilities()
    if name.startswith('cci'):
        x=np.arange(len(pr));p=1+2*(x&7);q=1+2*((x>>3)&7)
        return dict(success_probability=float(pr[p*q==143].sum()),
                    low_constraint_probability=float(pr[(p*q)%16==143%16].sum()))
    return dict(success_probability=float(pr[0]))

def counts_metrics(name,pub):
    if name.startswith('cci'):
        p=pub.data.p_readout.get_bitstrings();q=pub.data.q_readout.get_bitstrings()
        assert len(p)==len(q)==SHOTS
        c=Counter((1+2*int(a,2),1+2*int(b,2)) for a,b in zip(p,q))
        return dict(shots=len(p),joint_counts={f'{a}x{b}':v for (a,b),v in c.items()},
            success_probability=sum(v for (a,b),v in c.items() if a*b==143)/len(p),
            low_constraint_probability=sum(v for (a,b),v in c.items() if a*b%16==143%16)/len(p))
    counts=pub.data.c.get_counts();total=sum(counts.values())
    assert total==SHOTS
    return dict(shots=total,counts=counts,success_probability=sum(v for k,v in counts.items() if int(k,2)==0)/total)

def main():
    d=dict(experiment='QRR_Open_Plan_hardware_provenance',research_lead='Chase Lunsford / CaMaLabs',
        utc=datetime.now(timezone.utc).isoformat(),git_sha=os.environ.get('GITHUB_SHA'),
        workflow_run=os.environ.get('GITHUB_RUN_ID'),status='PREFLIGHT_PENDING',
        paid_runtime_authorized=False,shots_per_circuit=SHOTS,max_execution_time_seconds=CAP_SECONDS,
        max_native_twoq_per_circuit=CAP_TWOQ,max_depth=CAP_DEPTH,max_jobs=1,
        submission_performed=False,job_id=None,simulator_fallback=False,results=[])
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':
        return blocked(d,'Automatic reruns may not submit again.')
    token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
    if not token:return blocked(d,'Repository IBM credential missing.')
    opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
    inst=os.getenv('IBM_QUANTUM_INSTANCE','').strip()
    if inst:opts['instance']=inst
    try:
        service=QiskitRuntimeService(**opts)
        assert_open_plan_submission(service)
        backend=service.least_busy(operational=True,simulator=False,min_num_qubits=13)
        if backend.configuration().simulator is not False or not backend.status().operational:
            return blocked(d,'Physical operational QPU not proved.')
        proof=assert_open_plan_submission(service,backend)
        d.update(backend=backend.name,backend_qubits=backend.num_qubits,verified_plan='open')
        pairs=[
            [('cci_143_zero_round',build(143,4,0)),('cci_143_one_round',build(143,4,1))],
            [('monolithic_reference_echo',echo(3)),('stitched_reference_echo',echo(1))]]
        selected=[];d['preflight']=[]
        for group in pairs:
            compiled=[];stats=[]
            for name,qc in group:
                ideal=ideal_metrics(name,qc)
                pm=generate_preset_pass_manager(backend=backend,optimization_level=2,seed_transpiler=2075)
                isa=pm.run(qc)
                two=sum(len(i.qubits)==2 and i.operation.name!='barrier' for i in isa.data)
                info=dict(name=name,ideal=ideal,logical_qubits=qc.num_qubits,depth=isa.depth(),
                    native_twoq=two,operations=dict(isa.count_ops()),layout=str(isa.layout))
                stats.append(info);compiled.append((name,qc,isa))
            accepted=all(s['depth']<=CAP_DEPTH and s['native_twoq']<=CAP_TWOQ for s in stats)
            d['preflight'].append(dict(eligible=accepted,circuits=stats))
            if accepted:selected.extend(compiled)
        save(d);log(dict(event='preflight',groups=d['preflight']))
        if not selected:return blocked(d,'Neither matched circuit pair fits frozen caps.')
        assert len(selected)<=4
        for name,qc,isa in selected:
            for label,c in [('logical',qc),('native',isa)]:
                path=OUT/f'{name}_{label}.qpy'
                with path.open('wb') as f:qpy.dump(c,f)
        d['circuit_sha256']={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in OUT.glob('*.qpy')}
        d['selected']=[name for name,_,_ in selected]
        sampler=SamplerV2(mode=backend,options={'max_execution_time':CAP_SECONDS})
        proof=assert_open_plan_submission(service,backend)
        if not proof['open_plan_verified']:return blocked(d,'Final Open Plan proof failed.')
        d.update(final_open_plan_proof=True,status='SUBMISSION_ATTEMPT')
        save(d)
    except Exception as exc:
        return blocked(d,'Authentication, backend or circuit preflight failed: '+type(exc).__name__)
    # One call only. A network exception can be ambiguous; never retry here.
    try:
        job=sampler.run([isa for _,_,isa in selected],shots=SHOTS)
        d.update(status='SUBMITTED_REAL_QPU',submission_performed=True,job_id=job.job_id())
        save(d);log(dict(event='REAL_QPU_SUBMITTED',job_id=d['job_id'],backend=d['backend'],circuits=d['selected']))
    except Exception as exc:
        d.update(status='SUBMISSION_UNCONFIRMED_NO_RETRY',error_type=type(exc).__name__)
        save(d);log(d)
        return 1
    try:
        result=job.result(timeout=600)
        assert len(result)==len(selected)
        d['results']=[dict(name=name,**counts_metrics(name,pub)) for (name,_,_),pub in zip(selected,result)]
        d.update(status='MEASURED_REAL_QPU');save(d);log(d)
    except Exception as exc:
        d.update(status='SUBMITTED_RESULT_PENDING_OR_ERROR',error_type=type(exc).__name__)
        save(d);log(dict(event='REAL_QPU_RECEIPT',job_id=d['job_id'],status=d['status']))
    return 0

if __name__=='__main__':raise SystemExit(main())
