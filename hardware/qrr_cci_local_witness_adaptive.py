"""Register-specific phase witness calibration + held-out validation on Fez.
Two separately bounded Open Plan jobs; not factor recovery.
"""
import os,json
from collections import Counter
import math,random
from pathlib import Path
from datetime import datetime,timezone
from qiskit import QuantumCircuit,QuantumRegister,ClassicalRegister,qpy
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission
from qrr_hardware_provenance import snapshot,attach,sha256
OUT=Path('results/real_qpu/cci_local_witness_adaptive')
SHOTS=192;CAP=30

def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')
def block(d,reason):
    d.update(status='PREFLIGHT_BLOCKED',reason=reason);save(d);print(json.dumps(d,default=str),flush=True);return 1


# Two distinct QPU jobs, no retries; calibration must finish before validation.
# Each job is guarded independently and capped at 30 s, Open Plan only.
PIN=[136,142,144,143,123]
def layouts(b):
    g={i:set() for i in range(b.num_qubits)}
    for i,j in b.coupling_map.get_edges():g[i].add(j);g[j].add(i)
    def error(s,i):
        for name in ('cz','ecr','cx'):
            for edge in ((s,i),(i,s)):
                try:
                    e=b.target[name][edge].error
                    if e is not None:return float(e)
                except (KeyError,TypeError,AttributeError):pass
        raise ValueError(f'Missing native entangler error for {s}-{i}')
    props=b.properties(refresh=True)
    if props is None:raise RuntimeError('No current backend calibration')
    def rank(p):
        data,s,w=p[:3],p[3],p[4]
        if not all(props.is_qubit_operational(i) for i in p):raise ValueError('Nonoperational qubit')
        return sum(2*error(s,i)+float(props.readout_error(i))+10e-6/max(float(props.t2(i)),1e-9) for i in data)+float(props.readout_error(w))+10e-6/max(float(props.t2(w)),1e-9)
    candidates=[];skipped=Counter()
    for s,ns in g.items():
        if len(ns)!=3:continue
        data=sorted(ns)
        for w in sorted(set().union(*(g[i] for i in data))-{s,*data}):
            p=data+[s,w]
            if not set(p)&set(PIN):
                try:candidates.append((rank(p),p))
                except Exception as exc:
                    # IBM BackendPropertyError is not a ValueError. Reject only
                    # incomplete candidate records, not unknown programming errors.
                    if not isinstance(exc,(TypeError,ValueError,KeyError,AttributeError)) and type(exc).__name__!='BackendPropertyError':raise
                    skipped[type(exc).__name__+': '+str(exc)[:120]]+=1
                    continue
    print(json.dumps(dict(placement_candidates=len(candidates),rejected_calibration_candidates=dict(skipped))),flush=True)
    if not candidates:raise RuntimeError('No independent calibrated star')
    assert set(PIN[:3])<=g[PIN[3]]
    return {'pinned':PIN,'cci_t':min(candidates)[1]}

def circuit(ticks,bit,active,axis='X',angles=None,mode='training'):
    q=QuantumRegister(5,'q');w=ClassicalRegister(1,'w');d=ClassicalRegister(3,'d')
    s0=ClassicalRegister(2,'s0');s1=ClassicalRegister(2,'s1')
    c=QuantumCircuit(q,w,d,s0,s1)
    c.h(q[:3])
    if bit:c.z(q[:3])
    c.h(q[4]);c.barrier()
    for synd in (s0,s1):
        if ticks:c.delay(ticks,q,unit='dt')
        c.barrier()
        if active:
            for k,(a,b) in enumerate(((0,1),(1,2))):
                c.h(q[3]);c.cx(q[3],q[a]);c.cx(q[3],q[b]);c.h(q[3])
                c.measure(q[3],synd[k]);c.reset(q[3])
            for val,i in ((1,0),(3,1),(2,2)):
                with c.if_test((synd,val)):c.z(q[i])
        c.barrier()
    c.sdg(q[4]);c.h(q[4]);c.measure(q[4],w[0]);c.barrier()
    if angles is not None:
        # Deliberately keep identical conditional structure in all 3 controls.
        # 2*pi is physically identity up to global phase.
        with c.if_test((w,1)) as other:
            for i,a in enumerate(angles[1]):c.rz(float(a),q[i])
            c.barrier(q[:3])
        with other:
            for i,a in enumerate(angles[0]):c.rz(float(a),q[i])
            c.barrier(q[:3])
    c.barrier()
    if axis=='Y':c.sdg(q[:3])
    c.h(q[:3]);c.measure(q[:3],d)
    return c

def compile_batch(b,prov,ps,specs,stage):
    rows=[];circuits=[]
    random.Random(2849 if stage=='train' else 2850).shuffle(specs)
    for m in specs:
        p=ps[m['placement']]
        logical=attach(circuit(m['ticks'],m['bit'],m['active'],m.get('axis','X'),m.get('angles'),m['arm']),prov)
        isa=attach(generate_preset_pass_manager(backend=b,optimization_level=1,initial_layout=p,seed_transpiler=2075).run(logical),prov)
        two=0
        for inst in isa.data:
            if len(inst.qubits)==2 and inst.operation.name!='barrier':
                two+=1
                assert p[4] not in [isa.find_bit(q).index for q in inst.qubits]
        assert two<=16 and isa.depth()<=200
        if m.get('angles') is not None:
            assert any(i.operation.name=='if_else' and any(isa.find_bit(q).index in p[:3] for q in i.qubits) for i in isa.data)
        m=dict(m,native_twoq=two,depth=isa.depth(),physical=p)
        name=m['name']
        for label,qc in [('logical',logical),('native',isa)]:
            with (OUT/f'{name}_{label}.qpy').open('wb') as f:qpy.dump(qc,f)
        rows.append(m);circuits.append(isa)
    return rows,circuits

def read(pub,m):
    ws=pub.data.w.get_bitstrings();ds=pub.data.d.get_bitstrings()
    assert len(ws)==len(ds)==SHOTS
    b=m['bit'];counts=Counter(f'{w}:{s}' for w,s in zip(ws,ds))
    return dict(m, joint_counts=dict(counts),
       majority=sum(int(s.count('1')>=2)==b for s in ds)/SHOTS,
       exact=sum(s==str(b)*3 for s in ds)/SHOTS,
       bit_success=[sum(int(s[2-i])==b for s in ds)/SHOTS for i in range(3)])

def fit(rows,placement,active,ticks):
    # Pool sign-adjusted X/Y measurements of both known logical inputs.
    # Apply -atan2(Y,X) to each data qubit. Estimate conditional phase from
    # independent training shots; do not fit to validation outcomes.
    def moment(axis,w,i):
        tot=n=0
        for r in rows:
            if (r['placement'],r['active'],r['ticks'],r['axis'])!=(placement,active,ticks,axis):continue
            for key,k in r['joint_counts'].items():
                a,s=key.split(':')
                if w is not None and a!=str(w):continue
                n+=k;tot+=k*(1 if int(s[2-i])==r['bit'] else -1)
        return (tot/n if n else 0,n)
    def estimate(w,i,fallback=0):
        x,nx=moment('X',w,i);y,ny=moment('Y',w,i)
        mag=math.hypot(x,y)
        # Avoid fitting arbitrary angle if the conditional signal is weak.
        reliable=min(nx,ny)>=48 and mag>=.20
        return dict(angle=-math.atan2(y,x) if reliable else fallback,x=x,y=y,
                    magnitude=mag,nx=nx,ny=ny,reliable=reliable)
    pooled=[estimate(None,i) for i in range(3)]
    conditional=[[estimate(w,i,pooled[i]['angle']) for i in range(3)] for w in (0,1)]
    return dict(pooled=pooled,conditional=conditional)

def submit(d,service,b,ps,specs,stage):
    prov=snapshot(b,OUT,stage);d[stage+'_calibration']=prov
    meta,circs=compile_batch(b,prov,ps,specs,stage)
    d[stage+'_preflight']=meta;d['circuit_sha256']={p.name:sha256(p) for p in OUT.glob('*.qpy')};save(d)
    sampler=SamplerV2(mode=b,options={'max_execution_time':CAP,'dynamical_decoupling':{'enable':False},'twirling':{'enable_gates':False,'enable_measure':False}})
    assert assert_open_plan_submission(service,b)['open_plan_verified']
    d['status']=stage.upper()+'_SUBMISSION_ATTEMPT';save(d)
    job=sampler.run(circs,shots=SHOTS)
    d[stage+'_job_id']=job.job_id();save(d)
    print(json.dumps(dict(stage=stage,job_id=job.job_id())),flush=True)
    result=job.result(timeout=600)
    assert len(result)==len(circs)
    rows=[read(p,m) for p,m in zip(result,meta)]
    d[stage+'_results']=rows;save(d)
    try:d[stage+'_usage']=job.metrics().get('usage')
    except Exception:pass
    print(json.dumps(dict(stage=stage,results=rows),default=str),flush=True)
    return rows

def main():
    d=dict(experiment='CCI_T_local_witness_adaptive_phase',research_lead='Chase Lunsford / CaMaLabs',
       utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
       status='PREFLIGHT_PENDING',paid_runtime_authorized=False,max_jobs=2,max_execution_time_seconds_per_job=CAP,
       shots_per_circuit=SHOTS,simulator_fallback=False,no_postselection=True,no_intentional_witness_entanglement=True,
       scope='independent phase training and heldout X-memory validation; factoring gated separately')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return block(d,'No automatic retries')
    token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
    if not token:return block(d,'Missing IBM credential')
    opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
    inst=os.getenv('IBM_QUANTUM_INSTANCE','').strip()
    if inst:opts['instance']=inst
    try:
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service)
        b=service.backend('ibm_fez')
        if b.configuration().simulator is not False or not b.status().operational:return block(d,'Fez unavailable')
        assert_open_plan_submission(service,b)
        ps=layouts(b);d.update(backend=b.name,verified_plan='open',physical_layouts=ps)
        t=round(5e-6/float(b.dt)/16)*16
        specs=[]
        for p in ps:
            for active,delay in ((False,0),(False,t//2),(False,t),(True,t)):
                for bit in (0,1):
                    for axis in ('X','Y'):
                        specs.append(dict(name=f'train_{p}_{int(active)}_{delay}_{bit}_{axis}',placement=p,
                            active=active,ticks=delay,bit=bit,axis=axis,arm='training',angles=[[2*math.pi]*3,[-2*math.pi]*3]))
        rows=submit(d,service,b,ps,specs,'train')
        fits={f'{p}_{int(active)}':fit(rows,p,active,t) for p in ps for active in (False,True)}
        d['phase_fits']=fits;save(d)
        specs=[]
        for p in ps:
            for active in (False,True):
                f=fits[f'{p}_{int(active)}']
                pool=[x['angle'] for x in f['pooled']]
                local=[[x['angle'] for x in w] for w in f['conditional']]
                for bit in (0,1):
                    # Fixed phase, learned mean-only, learned witness, reversed mapping.
                    # Same syndrome schedule and branch structure for all four.
                    for arm,angles in [('fixed',[[-.33]*3,[.33]*3]),('mean',[pool,[a+2*math.pi for a in pool]]),
                                       ('local',local),('reversed',local[::-1]),('identity',[[2*math.pi]*3,[-2*math.pi]*3])]:
                        specs.append(dict(name=f'validate_{p}_{int(active)}_{bit}_{arm}',placement=p,active=active,
                            ticks=t,bit=bit,axis='X',arm=arm,angles=angles))
        val=submit(d,service,b,ps,specs,'validate')
        summary={}
        for p in ps:
            for active in (False,True):
                for arm in ('fixed','mean','local','reversed','identity'):
                    rr=[r for r in val if r['placement']==p and r['active']==active and r['arm']==arm]
                    summary[f'{p}_{int(active)}_{arm}']={k:sum(r[k] for r in rr)/len(rr) for k in ('exact','majority')}
        d['summary']=summary
        d['status']='MEASURED_REAL_QPU';d['factor_transfer']='Pending independent validation review; no factoring claim'
        save(d);print(json.dumps(d,default=str),flush=True);return 0
    except Exception as e:
        d.update(status='STOPPED_NO_RETRY',reason=type(e).__name__+': '+str(e)[:400]);save(d)
        print(json.dumps(d,default=str),flush=True);return 1
if __name__=='__main__':raise SystemExit(main())
