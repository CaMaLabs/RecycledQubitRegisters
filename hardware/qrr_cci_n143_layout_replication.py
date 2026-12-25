"""Repeat N143 matched-phase CCI under paired layout and readout controls.
A diagnostic for hardware, not a new factoring algorithm.
"""
import os,json,math,random
from pathlib import Path
from datetime import datetime,timezone
from qiskit import QuantumCircuit,ClassicalRegister,qpy
from qiskit.quantum_info import Statevector
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission
from qrr_hardware_provenance import snapshot,attach,sha256
from qrr_cci_topology_carry_reuse import prep,decode,native_stats,get_layout
from qrr_cci_grover_matched_domain import build,oracle
from qrr_cci_grover_optimized_fair import build_opt,schedule
OUT=Path('results/real_qpu/cci_n143_layout_replication')
SHOTS=192;CAP=30;N=143;W=4
PRIOR_PHYSICAL={142,143,144,145,146}

def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')

def logicals():
    f=oracle(N,W,True)
    a=build(N,W,'cci_projected',1,math.pi/2,f)
    b=build_opt(prep(N,W),5,2,'cci_projected',f,schedule(.5,'exact'),'anf')
    for c in (a,b):
        prob=Statevector.from_instruction(c).probabilities()
        assert abs(sum(v for i,v in enumerate(prob) if math.prod(decode(i,W))==N)-1)<1e-9
    return {'previous':a,'current':b}

def calibration_score(b,c,final):
    cost=0.;missing=0
    for inst in c.data:
        name=inst.operation.name
        if name in ('barrier','delay'):continue
        ix=tuple(c.find_bit(q).index for q in inst.qubits)
        try:
            e=b.target[name][ix].error
            if e is None or not math.isfinite(e):raise ValueError()
            cost-=math.log(max(1e-12,1-e))
        except Exception:
            if name!='rz':missing+=1
    for q in final:
        try:
            e=b.target['measure'][(q,)].error
            if e is None or not math.isfinite(e):raise ValueError()
            cost-=math.log(max(1e-12,1-e))
        except Exception:missing+=1
    return cost,missing

def compile_one(b,c,seed,initial=None):
    pm=generate_preset_pass_manager(backend=b,optimization_level=3,seed_transpiler=seed,initial_layout=initial)
    native=pm.run(c);ini,fin=get_layout(native);two,depth,used=native_stats(native)
    score,missing=calibration_score(b,native,fin)
    return dict(seed=seed,initial=ini,final=fin,two=two,depth=depth,used=used,calibration_cost=score,
                missing_calibration=missing),native

def candidate_layouts(b,c):
    rows=[];props=b.properties(refresh=True);g={i:set() for i in range(b.num_qubits)}
    for a,z in b.coupling_map.get_edges():g[a].add(z);g[z].add(a)
    def quality(q):
        try:
            if not props.is_qubit_operational(q):return 1e6
            r=props.readout_error(q);t=props.t2(q)
            return float(r)+3e-6/float(t)
        except Exception:return 1e6
    qs={q:quality(q) for q in g}
    rng=random.Random(87311);layouts=[]
    # Include several alternative paths across the calibrated graph.
    for root in sorted(g,key=lambda x:(qs[x],x))[:20]:
        walk=[root]
        while len(walk)<c.num_qubits:
            frontier=sorted(set().union(*(g[q] for q in walk))-set(walk),key=lambda q:qs[q])
            frontier=[q for q in frontier if qs[q]<1e5]
            if not frontier:break
            walk.append(rng.choice(frontier[:min(3,len(frontier))]))
        if len(walk)==c.num_qubits:layouts.append(walk)
    for seed,layout in [(2075,None),(2076,None),(2077,None),(2078,None)]+[(2075,x) for x in layouts]:
        try:
            row,native=compile_one(b,c,seed,layout)
            if row['two']<=36 and row['depth']<=150 and all(qs[q]<1e5 for q in row['used']):
                rows.append((row,native))
        except Exception:continue
    if not rows:raise RuntimeError('No acceptable layouts')
    baseline=next((x for x in rows if x[0]['seed']==2075 and set(x[0]['used'])==PRIOR_PHYSICAL),rows[0])
    minimum=min(x[0]['two'] for x in rows)
    shortlist=[x for x in rows if x[0]['two']<=minimum+4 and x[0]['missing_calibration']==0]
    if not shortlist:shortlist=rows
    order=sorted(shortlist,key=lambda x:(x[0]['missing_calibration'],x[0]['calibration_cost'],x[0]['two'],x[0]['depth']))
    best=next((x for x in order if x[0]['initial']!=baseline[0]['initial']),order[0])
    distinct=next((x for x in order if not set(x[0]['used'])&set(baseline[0]['used']) and x[0]['initial']!=best[0]['initial']),None)
    if distinct is None:distinct=next((x for x in order if x[0]['initial'] not in (baseline[0]['initial'],best[0]['initial'])),None)
    selected={'historical_seed':baseline,'calibrated':best}
    if distinct:selected['independent']=distinct
    return selected,[r for r,c in rows]

def measured(c,ix):
    c=c.copy();cr=ClassicalRegister(len(ix),'meas');c.add_register(cr);c.measure(ix,cr);return c

def fixed_compile(b,c):
    pm=generate_preset_pass_manager(backend=b,initial_layout=list(range(b.num_qubits)),optimization_level=0,routing_method='none',seed_transpiler=2075)
    return pm.run(c)

def main():
    d=dict(experiment='CCI_N143_layout_replication',research_lead='Chase Lunsford / CaMaLabs',utc=datetime.now(timezone.utc).isoformat(),
        git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),status='PREFLIGHT_PENDING',
        paid_runtime_authorized=False,simulator_fallback=False,no_postselection=True,max_jobs=1,max_execution_time_seconds_per_job=CAP,
        shots_per_circuit=SHOTS,prior_physical=sorted(PRIOR_PHYSICAL),scope='Paired exact CCI circuit versions, calibration-selected layouts, interleaved repetitions, all-zero/all-one readout controls and native mirror control. No feedback or mitigation.')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return 1
    try:
        ls=logicals()
        token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
        if not token:raise RuntimeError('Missing IBM credential')
        opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
        if os.getenv('IBM_QUANTUM_INSTANCE','').strip():opts['instance']=os.getenv('IBM_QUANTUM_INSTANCE').strip()
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service);b=service.backend('ibm_fez')
        if b.configuration().simulator is not False or not b.status().operational:raise RuntimeError('Fez unavailable')
        assert_open_plan_submission(service,b)
        prov=snapshot(b,OUT,'replication');d['calibration']=prov
        selected,audit=candidate_layouts(b,ls['current']);d['layout_search']=audit
        circuits=[];meta=[]
        for label,(r,native) in selected.items():
            for version,logical in ls.items():
                rr,u=compile_one(b,logical,r['seed'],r['initial'])
                if rr['two']>36 or rr['depth']>150:continue
                arms={'forward':measured(u,rr['final'])}
                echo=u.copy();echo.barrier(*rr['used']);echo.compose(u.inverse(),inplace=True)
                arms['mirror']=fixed_compile(b,measured(echo,rr['initial']))
                for bit in (0,1):
                    z=QuantumCircuit(b.num_qubits)
                    if bit:z.x(rr['final'])
                    arms[f'readout_{bit}']=fixed_compile(b,measured(z,rr['final']))
                for endpoint,c in arms.items():
                    if version=='previous' and endpoint.startswith('readout'):continue
                    c=attach(c,prov);two,depth,used=native_stats(c)
                    if two>72 or depth>340:continue
                    name=f'{label}_{version}_{endpoint}'
                    with (OUT/f'{name}.qpy').open('wb') as f:qpy.dump(c,f)
                    for rep in range(2):
                        meta.append(dict(name=name,layout=label,version=version,endpoint=endpoint,repeat=rep,
                            native_twoq=two,native_depth=depth,placement=rr));circuits.append(c)
        order=list(range(len(circuits)));random.Random(87102).shuffle(order)
        circuits=[circuits[i] for i in order];meta=[meta[i] for i in order]
        d['preflight']=meta;d['circuit_sha256']={p.name:sha256(p) for p in OUT.glob('*.qpy')};save(d)
        if not circuits:raise RuntimeError('No feasible replication circuits')
        sampler=SamplerV2(mode=b,options={'max_execution_time':CAP,'dynamical_decoupling':{'enable':False},'twirling':{'enable_gates':False,'enable_measure':False}})
        assert assert_open_plan_submission(service,b)['open_plan_verified']
        d['status']='SUBMISSION_ATTEMPT';save(d);job=sampler.run(circuits,shots=SHOTS);d['job_id']=job.job_id();save(d)
        print(json.dumps(dict(job_id=job.job_id())),flush=True)
        result=job.result(timeout=600);assert len(result)==len(meta)
        out=[]
        for pub,s in zip(result,meta):
            counts=pub.data.meas.get_counts();total=sum(counts.values())
            if s['endpoint']=='forward':hits=sum(v for bit,v in counts.items() if math.prod(decode(int(bit,2),W))==N)
            else:hits=counts.get('11111' if s['endpoint']=='readout_1' else '00000',0)
            out.append(dict(s,counts=counts,shots=total,hits=hits,success=hits/total))
        d['results']=out;d['status']='MEASURED_REAL_QPU';save(d);print(json.dumps(d,default=str),flush=True);return 0
    except Exception as e:
        d.update(status='STOPPED_NO_RETRY',reason=type(e).__name__+': '+str(e)[:400]);save(d)
        print(json.dumps(d,default=str),flush=True);return 1
if __name__=='__main__':raise SystemExit(main())
