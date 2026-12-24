"""One guarded, open-plan-only QPU provenance batch. No automatic retry.
Existing small CCI and generic stitched arithmetic circuits; no new algorithm.
"""
import json,os,hashlib,math,time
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

OUT=Path('results/real_qpu/cci_t_calibration_control')
SHOTS=256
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
    d=dict(experiment='CCI_T_calibration_independent_control',research_lead='Chase Lunsford / CaMaLabs',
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
        backend=service.backend('ibm_fez')
        if backend.configuration().simulator is not False or not backend.status().operational or backend.num_qubits<13:
            return blocked(d,'Physical operational QPU not proved.')
        proof=assert_open_plan_submission(service,backend)
        d.update(backend=backend.name,backend_qubits=backend.num_qubits,verified_plan='open')
        # All candidate layouts originate from the unweighted coupling
        # graph and a basis-gate list, with no backend error properties.
        # Compare two selection objectives on that identical candidate pool.
        d['selection_policy']='same topology-only candidate pool; topology winner by CZ count then depth, calibration winner by summed calibrated error proxy'
        d['candidate_layout_seeds']=list(range(2091,2115))
        d['routing_seed']=2075
        properties=backend.properties()
        d['calibration_timestamp']=getattr(properties,'last_update_date',None)
        if properties is not None:
            (OUT/'calibration.json').write_text(json.dumps(properties.to_dict(),default=str,indent=2))
        qc=build(143,4,0);label='cci_143_preparation';ideal=ideal_metrics(label,qc)
        topology=dict(coupling_map=backend.coupling_map,basis_gates=['rz','sx','x','cz'],
                      optimization_level=2,layout_method='sabre',routing_method='sabre')
        def layout_of(isa):
            return list(isa.layout.initial_index_layout(filter_ancillas=True))
        def stats(isa,seed):
            loss=0.;missing=0;two=0
            for inst in isa.data:
                name=inst.operation.name
                if name in ('barrier','delay'):continue
                qargs=tuple(isa.find_bit(q).index for q in inst.qubits)
                two+=int(len(qargs)==2)
                try:
                    prop=backend.target[name][qargs]
                    error=prop.error if prop is not None else None
                    if error is None or not 0<=float(error)<1:missing+=1
                    else:loss-=math.log1p(-float(error))
                except (KeyError,TypeError,AttributeError,ValueError):missing+=1
            return dict(seed=seed,initial_layout=layout_of(isa),native_twoq=two,
                    depth=isa.depth(),gate_error_proxy=loss,missing_error_properties=missing,
                    operations=dict(isa.count_ops()))
        base=generate_preset_pass_manager(backend=backend,optimization_level=2,seed_transpiler=2075).run(qc)
        default=stats(base,2075)
        candidates=[];seen=set();proposal_failures=[]
        for seed in d['candidate_layout_seeds']:
            try:
                proposal=generate_preset_pass_manager(**topology,seed_transpiler=seed).run(qc)
                layout=layout_of(proposal)
                if len(layout)!=qc.num_qubits or tuple(layout) in seen:continue
                seen.add(tuple(layout))
                neutral=generate_preset_pass_manager(**topology,seed_transpiler=2075,initial_layout=layout).run(qc)
                # Fixed layout and routing seed on real target for eventual submission.
                isa=generate_preset_pass_manager(backend=backend,optimization_level=2,
                    seed_transpiler=2075,initial_layout=layout).run(qc)
                m=stats(isa,seed)
                m['topology_only_twoq']=sum(len(i.qubits)==2 and i.operation.name!='barrier' for i in neutral.data)
                m['topology_only_depth']=neutral.depth()
                candidates.append((m,isa))
            except Exception as exc:proposal_failures.append(dict(seed=seed,type=type(exc).__name__))
        eligible=[(m,isa) for m,isa in candidates if m['depth']<=CAP_DEPTH and m['native_twoq']<=CAP_TWOQ]
        calibrated=[(m,isa) for m,isa in eligible if m['missing_error_properties']==0]
        d['preflight']=dict(ideal=ideal,default=default,candidates=[m for m,_ in candidates],
                            proposal_failures=proposal_failures)
        if not eligible or not calibrated or default['depth']>CAP_DEPTH or default['native_twoq']>CAP_TWOQ:
            return blocked(d,'No complete matched three-arm comparison within frozen caps.')
        topo,ti=min(eligible,key=lambda x:(x[0]['topology_only_twoq'],x[0]['topology_only_depth'],x[0]['seed']))
        calib,ci=min(calibrated,key=lambda x:(x[0]['gate_error_proxy'],x[0]['native_twoq'],x[0]['depth'],x[0]['seed']))
        d['preflight'].update(topology_only=topo,calibration_guided=calib,
            same_selected_layout=topo['initial_layout']==calib['initial_layout'])
        selected=[(label+'_default',qc,base),(label+'_topology_only',qc,ti),(label+'_calibration_guided',qc,ci)]
        save(d);log(dict(event='preflight',comparison=d['preflight']))
        if not selected:return blocked(d,'Neither matched circuit pair fits frozen caps.')
        assert len(selected)==3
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
