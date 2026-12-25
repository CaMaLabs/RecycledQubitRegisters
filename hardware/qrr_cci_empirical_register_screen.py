"""CCI empirical register screening; independent from phase-accumulator feedback.
Train only on known diagnostics, then validate factor recovery in a separate job.
"""
import os,json,math,random
from pathlib import Path
from datetime import datetime,timezone
from qiskit import QuantumCircuit,qpy
from qiskit.quantum_info import Statevector
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission
from qrr_hardware_provenance import snapshot,attach,sha256
from qrr_cci_n143_layout_replication import logicals,candidate_layouts,compile_one,measured,fixed_compile
from qrr_cci_grover_optimized_fair import build_opt,schedule
from qrr_cci_grover_matched_domain import oracle
from qrr_cci_topology_carry_reuse import prep,decode,native_stats
OUT=Path('results/real_qpu/cci_empirical_register_screen')
SHOTS=192;CAP=30

def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')

def submit(d,service,b,prov,stage,pairs):
    rng=random.Random(1173 if stage=='screen' else 1174);rng.shuffle(pairs)
    cs=[];meta=[]
    for s,c in pairs:
        c=attach(c,prov);two,depth,used=native_stats(c)
        if two>72 or depth>340:continue
        s=dict(s,native_twoq=two,native_depth=depth)
        name=s['name']
        with (OUT/f'{name}.qpy').open('wb') as f:qpy.dump(c,f)
        cs.append(c);meta.append(s)
    d[stage+'_preflight']=meta;d['circuit_sha256']={p.name:sha256(p) for p in OUT.glob('*.qpy')};save(d)
    if not cs:raise RuntimeError('No feasible '+stage+' circuits')
    sampler=SamplerV2(mode=b,options={'max_execution_time':CAP,'dynamical_decoupling':{'enable':False},'twirling':{'enable_gates':False,'enable_measure':False}})
    assert assert_open_plan_submission(service,b)['open_plan_verified']
    d['status']=stage.upper()+'_SUBMISSION_ATTEMPT';save(d);job=sampler.run(cs,shots=SHOTS)
    d[stage+'_job_id']=job.job_id();save(d);print(json.dumps(dict(stage=stage,job_id=job.job_id())),flush=True)
    result=job.result(timeout=600);assert len(result)==len(meta)
    rows=[]
    for pub,s in zip(result,meta):
        counts=pub.data.meas.get_counts();total=sum(counts.values())
        if stage=='screen':hits=counts.get(s['target'],0)
        else:hits=sum(v for bit,v in counts.items() if math.prod(decode(int(bit,2),4))==s['N'])
        rows.append(dict(s,counts=counts,shots=total,hits=hits,success=hits/total))
    d[stage+'_results']=rows;save(d);return rows

def main():
    d=dict(experiment='CCI_empirical_register_screen',research_lead='Chase Lunsford / CaMaLabs',utc=datetime.now(timezone.utc).isoformat(),
        git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),status='PREFLIGHT_PENDING',
        paid_runtime_authorized=False,simulator_fallback=False,no_postselection=True,max_jobs=2,max_execution_time_seconds_per_job=CAP,
        shots_per_circuit=SHOTS,scope='Train layout selection only on readout patterns, native mirror and idle Ramsey. Select before factor validation; no phase correction or witness filtering.')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return 1
    try:
        token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
        if not token:raise RuntimeError('Missing IBM credential')
        opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
        if os.getenv('IBM_QUANTUM_INSTANCE','').strip():opts['instance']=os.getenv('IBM_QUANTUM_INSTANCE').strip()
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service);b=service.backend('ibm_fez')
        if b.configuration().simulator is not False or not b.status().operational:raise RuntimeError('Fez unavailable')
        assert_open_plan_submission(service,b)
        prov=snapshot(b,OUT,'screen');d['screen_calibration']=prov
        current=logicals()['current'];selected,audit=candidate_layouts(b,current)
        # Force a previously successful independent region as a candidate if still viable.
        try:
            r,u=compile_one(b,current,2075,[16,3,23,2,4])
            if r['two']<=36 and r['depth']<=150 and all(r['initial']!=v[0]['initial'] for v in selected.values()):
                selected['prior_empirical']=(r,u)
        except Exception as e:d['prior_empirical_unavailable']=str(e)[:200]
        d['layout_search']=audit;d['placements']={k:r for k,(r,u) in selected.items()}
        pairs=[];ticks=max(16,round(2e-6/float(b.dt)/16)*16)
        for label,(r,u) in selected.items():
            patterns=('00000','11111','01010','10101')
            for bitstr in patterns:
                q=QuantumCircuit(b.num_qubits)
                for i,v in enumerate(reversed(bitstr)):
                    if v=='1':q.x(r['final'][i])
                q=fixed_compile(b,measured(q,r['final']))
                pairs.append((dict(name=f'{label}_readout_{bitstr}',layout=label,endpoint='readout',target=bitstr),q))
            e=u.copy();e.barrier(*r['used']);e.compose(u.inverse(),inplace=True)
            e=fixed_compile(b,measured(e,r['initial']))
            for rep in range(2):pairs.append((dict(name=f'{label}_mirror_{rep}',layout=label,endpoint='mirror',target='00000'),e))
            for rep in range(2):
                q=QuantumCircuit(b.num_qubits);q.h(r['initial']);q.delay(ticks,r['initial'],unit='dt');q.h(r['initial'])
                q=fixed_compile(b,measured(q,r['initial']))
                pairs.append((dict(name=f'{label}_ramsey_{rep}',layout=label,endpoint='ramsey',target='00000'),q))
        train=submit(d,service,b,prov,'screen',pairs)
        scores={}
        for label in selected:
            parts={}
            for endpoint in ('readout','mirror','ramsey'):
                a=[v for v in train if v['layout']==label and v['endpoint']==endpoint]
                if a:parts[endpoint]=sum(v['hits'] for v in a)/sum(v['shots'] for v in a)
            if len(parts)==3:
                scores[label]=dict(parts,score=(parts['readout']*parts['mirror']*parts['ramsey'])**(1/3))
        if not scores:raise RuntimeError('Incomplete empirical screening')
        winner=max(scores,key=lambda k:scores[k]['score']);d['screen_scores']=scores;d['selected_before_validation']=winner;save(d)
        prov=snapshot(b,OUT,'validation');d['validation_calibration']=prov
        pairs=[]
        # All placements are evaluated in validation to test the predictive policy;
        # no validation data enters the selection.
        for N,p in ((91,.25),(143,.5)):
            f=oracle(N,4,True);c=build_opt(prep(N,4),5,2,'cci_projected',f,schedule(p,'exact'),'anf')
            prob=Statevector.from_instruction(c).probabilities()
            assert abs(sum(v for i,v in enumerate(prob) if math.prod(decode(i,4))==N)-1)<1e-8
            for label,(r,u) in selected.items():
                rr,isa=compile_one(b,c,2075,r['initial'])
                for rep in range(2):
                    pairs.append((dict(name=f'{label}_N{N}_{rep}',layout=label,N=N,repeat=rep,
                         selected_by_screen=label==winner,placement=rr),measured(isa,rr['final'])))
        submit(d,service,b,prov,'validation',pairs)
        d['status']='MEASURED_REAL_QPU';save(d);print(json.dumps(d,default=str),flush=True);return 0
    except Exception as e:
        d.update(status='STOPPED_NO_RETRY',reason=type(e).__name__+': '+str(e)[:400]);save(d)
        print(json.dumps(d,default=str),flush=True);return 1
if __name__=='__main__':raise SystemExit(main())
