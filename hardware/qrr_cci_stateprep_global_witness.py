"""CCI arithmetic-conditioned state preparation: local and global phase witnesses.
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
OUT=Path('results/real_qpu/cci_stateprep_global_witness')
SHOTS=192;CAP=30

def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')
def block(d,reason):
    d.update(status='PREFLIGHT_BLOCKED',reason=reason);save(d);print(json.dumps(d,default=str),flush=True);return 1



from qiskit.quantum_info import Statevector
import itertools
PRIOR=Path('results/real_qpu/cci_local_witness_adaptive/receipt_51670773240.json')

# Triangular Boolean-polynomial product constraints from public N.
# p=9+2a+4b, q odd mod16; no factor table or oracle answer encoded.
def mul(a,b):
    r=set()
    for x in a:
        for y in b:r^={x|y}
    return r
def add(a,b):
    out=[];carry=set()
    for x,y in zip(a,b):
        out.append(x^y^carry);carry=mul(x,y)^mul(x^y,carry)
    return out
def product(p,q):
    out=[set() for _ in p]
    for i,a in enumerate(p):
        out=add(out,[set() for _ in range(i)]+[mul(a,b) for b in q[:len(p)-i]])
    return out
def polys(N):
    p=[{0},{1},{2},{0}];q=[{0},set(),set(),set()]
    for k in range(1,4):q[k]=product(p,q)[k]^({0} if (N>>k)&1 else set())
    return q[1:]
def prep(N):
    c=QuantumCircuit(5,name=f'CCI_A_{N}')
    c.h([0,1])
    for i,terms in enumerate(polys(N),2):
        for m in sorted(terms):
            if m==0:c.x(i)
            elif m in (1,2):c.cx(m-1,i)
            else:c.ccx(0,1,i)
    return c
def ideal(N):
    a=prep(N);p=Statevector.from_instruction(a).probabilities()
    valid=factors=0
    for i,prob in enumerate(p):
        x=9+2*(i&3);y=1+2*((i>>2)&7)
        valid+=prob*(x*y%16==N%16);factors+=prob*(x*y==N)
    assert abs(valid-1)<1e-10
    assert abs(Statevector.from_instruction(a.compose(a.inverse())).probabilities()[0]-1)<1e-10
    return dict(mod16=valid,factors=factors,polys=[sorted(t) for t in polys(N)],operations=dict(a.count_ops()))

def placements(b):
    g={i:set() for i in range(b.num_qubits)}
    for i,j in b.coupling_map.get_edges():g[i].add(j);g[j].add(i)
    props=b.properties(refresh=True)
    prior=json.loads(PRIOR.read_text());stability={}
    for name,p in prior['physical_layouts'].items():
        for i,v in zip(p[:3],prior['phase_fits'][name+'_0']['pooled']):stability[i]=v['magnitude']
    def ge(i,j):
        for name in ('cz','ecr','cx'):
            for edge in ((i,j),(j,i)):
                try:
                    e=b.target[name][edge].error
                    if e is not None:return float(e)
                except (KeyError,TypeError,AttributeError):pass
        raise ValueError('missing gate error')
    cache={}
    def properties(i):
        if i not in cache:
            try:
                if not props.is_qubit_operational(i):raise ValueError('disabled')
                cache[i]=(float(props.readout_error(i)),float(props.t2(i)))
                if not all(math.isfinite(x) for x in cache[i]) or cache[i][1]<=0:raise ValueError('bad calibration')
            except Exception as e:
                if not isinstance(e,(ValueError,KeyError,TypeError,AttributeError)) and type(e).__name__!='BackendPropertyError':raise
                cache[i]=None
        return cache[i]
    rows=[]
    for mid in g:
        for p0,p1 in itertools.permutations(sorted(g[mid]),2):
            for q0,q1 in itertools.product(sorted(g[p0]-{mid,p1}),sorted(g[p1]-{mid,p0})):
                data=[p0,p1,q0,q1,mid]
                if len(set(data))!=5:continue
                for wp,wq in itertools.product(sorted((g[p0]|g[p1])-set(data)),
                                                sorted((g[q0]|g[q1]|g[mid])-set(data))):
                    ph=data+[wp,wq]
                    if len(set(ph))!=7 or any(properties(i) is None for i in ph):continue
                    try:score=sum(ge(i,j) for i,j in ((p0,q0),(p0,mid),(p1,q1),(p1,mid)))
                    except ValueError:continue
                    score+=sum(cache[i][0]+10e-6/cache[i][1] for i in ph)
                    empirical=score+sum(.7*(1-stability[i]) if i in stability else .35 for i in data)
                    rows.append((score,empirical,ph))
    if not rows:raise RuntimeError('No calibrated direct-edge witness pattern')
    empirical=min(rows,key=lambda x:(x[1],x[0],x[2]))
    others=[r for r in rows if not set(r[2])&set(empirical[2])]
    if not others:raise RuntimeError('No disjoint control layout')
    conventional=min(others,key=lambda x:(x[0],x[2]))
    return {'empirical':empirical[2],'calibration':conventional[2]},dict(empirical=empirical,calibration=conventional,candidates=len(rows))

ZERO=[[2*math.pi]*5,[-2*math.pi]*5]
def circuit(m):
    q=QuantumRegister(7,'q');w=ClassicalRegister(2,'w');d=ClassicalRegister(5,'d')
    c=QuantumCircuit(q,w,d)
    # Both witnesses are read in the matched arms; only one is prepared/read in
    # global_single, so the actual one-witness cost is also measured.
    single=m['arm']=='global_single'
    c.h(q[5])
    if not single:c.h(q[6])
    c.barrier()
    if m['endpoint']=='ramsey':
        c.h(q[:5])
        if m.get('bit',0):c.z(q[:5])
    else:c.compose(prep(m['N']),qubits=q[:5],inplace=True)
    c.barrier()
    if m['ticks']:c.delay(m['ticks'],q,unit='dt')
    if m.get('injection',0):c.rz(m['injection'],q[:5])
    c.barrier();c.sdg(q[5]);c.h(q[5]);c.measure(q[5],w[0])
    if not single:c.sdg(q[6]);c.h(q[6]);c.measure(q[6],w[1])
    c.barrier()
    if m['arm']=='direct':
        for i,a in enumerate(m['angles'][0]):c.rz(a,q[i])
    elif m['arm']!='no_feedback':
        angles=m['angles']
        for i in range(5):
            idx=int(i>=2)
            if m['arm']=='crossed':idx=1-idx
            if m['arm'] in ('global','global_single'):idx=0
            with c.if_test((w[idx],1)) as alt:c.rz(float(angles[1][i]),q[i])
            with alt:c.rz(float(angles[0][i]),q[i])
    c.barrier()
    if m['endpoint']=='ramsey':
        if m['axis']=='Y':c.sdg(q[:5])
        c.h(q[:5])
    elif m['endpoint']=='return':c.compose(prep(m['N']).inverse(),qubits=q[:5],inplace=True)
    c.measure(q[:5],d)
    return c

def compile_batch(b,ps,prov,specs):
    rows=[];cs=[]
    random.Random(3701+len(specs)).shuffle(specs)
    for m in specs:
        p=ps[m['placement']]
        a=attach(circuit(m),prov)
        isa=attach(generate_preset_pass_manager(backend=b,optimization_level=0,initial_layout=p,seed_transpiler=2075).run(a),prov)
        two=0
        for inst in isa.data:
            if len(inst.qubits)==2 and inst.operation.name!='barrier':
                two+=1
                assert not set(p[5:])&{isa.find_bit(q).index for q in inst.qubits},'Witness entangled by routing'
        assert two<=16 and isa.depth()<=180,(m['name'],two,isa.depth())
        nbranch=sum(i.operation.name=='if_else' for i in isa.data)
        assert nbranch==(0 if m['arm'] in ('direct','no_feedback') else 5),(m['name'],nbranch)
        for label,qc in [('logical',a),('native',isa)]:
            with (OUT/f"{m['name']}_{label}.qpy").open('wb') as f:qpy.dump(qc,f)
        rows.append(dict(m,physical=p,native_twoq=two,depth=isa.depth(),feedback_branches=nbranch));cs.append(isa)
    return rows,cs

def read(pub,m):
    ws=pub.data.w.get_bitstrings();ds=pub.data.d.get_bitstrings()
    assert len(ws)==len(ds)==SHOTS
    r=dict(m,joint_counts=dict(Counter(f'{w}:{s}' for w,s in zip(ws,ds))))
    if m['endpoint']=='ramsey':
        r['expectations']=[sum(1 if int(s[4-i])==m.get('bit',0) else -1 for s in ds)/SHOTS for i in range(5)]
    else:
        good=[];factor=[];valid=[]
        for s in ds:
            i=int(s,2);p=9+2*(i&3);q=1+2*((i>>2)&7)
            valid.append(p*q%16==m['N']%16);factor.append(p*q==m['N'])
            good.append(s=='00000')
        if m['endpoint']=='return':r['return_rate']=sum(good)/SHOTS
        else:r.update(mod16=sum(valid)/SHOTS,factors=sum(factor)/SHOTS)
        if m['arm'] in ('global','global_single'):
            mask=[int(w[-1])==m['accept_bit'] for w in ws]
            g=good if m['endpoint']=='return' else valid
            n=sum(mask);hit=sum(a and b for a,b in zip(mask,g))
            r['filter']=dict(accepted=n,coverage=n/SHOTS,conditional_success=hit/n if n else None,
                             unconditional_accepted_success=hit/SHOTS)
    return r

def fit(rows,placement,t,global_ref=False):
    def moment(axis,w,i):
        n=tot=0
        for r in rows:
            if (r['placement'],r['ticks'],r['axis'])!=(placement,t,axis):continue
            for key,k in r['joint_counts'].items():
                a,s=key.split(':');idx=0 if global_ref else int(i>=2)
                if w is not None and int(a[1-idx])!=w:continue
                n+=k;tot+=k*(1 if int(s[4-i])==r['bit'] else -1)
        return (tot/n if n else 0,n)
    def est(w,i,fallback=0):
        x,nx=moment('X',w,i);y,ny=moment('Y',w,i);mag=math.hypot(x,y)
        reliable=min(nx,ny)>=48 and mag>=.2
        return dict(angle=-math.atan2(y,x) if reliable else fallback,x=x,y=y,magnitude=mag,nx=nx,ny=ny,reliable=reliable)
    pool=[est(None,i) for i in range(5)]
    cond=[[est(w,i,pool[i]['angle']) for i in range(5)] for w in (0,1)]
    # Confidence flag defined exclusively by independent training data.
    scores=[sum(x['magnitude'] if x['reliable'] else 0 for x in w)/5 for w in cond]
    return dict(pooled=pool,conditional=cond,accept_bit=int(scores[1]>scores[0]),confidence=scores)

def submit(d,service,b,ps,specs,stage):
    prov=snapshot(b,OUT,stage);d[stage+'_calibration']=prov
    meta,cs=compile_batch(b,ps,prov,specs)
    d[stage+'_preflight']=meta;d['circuit_sha256']={p.name:sha256(p) for p in OUT.glob('*.qpy')};save(d)
    sampler=SamplerV2(mode=b,options={'max_execution_time':CAP,'dynamical_decoupling':{'enable':False},'twirling':{'enable_gates':False,'enable_measure':False}})
    assert assert_open_plan_submission(service,b)['open_plan_verified']
    d['status']=stage.upper()+'_SUBMISSION_ATTEMPT';save(d)
    job=sampler.run(cs,shots=SHOTS);d[stage+'_job_id']=job.job_id();save(d)
    print(json.dumps(dict(stage=stage,job_id=job.job_id())),flush=True)
    result=job.result(timeout=600);assert len(result)==len(cs)
    rows=[read(p,m) for p,m in zip(result,meta)];d[stage+'_results']=rows;save(d)
    try:d[stage+'_usage']=job.metrics().get('usage')
    except Exception:pass
    print(json.dumps(dict(stage=stage,results=rows),default=str),flush=True)
    return rows

def main():
    d=dict(experiment='CCI_T_stateprep_global_local_witness',research_lead='Chase Lunsford / CaMaLabs',
       utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
       status='PREFLIGHT_PENDING',paid_runtime_authorized=False,max_jobs=2,max_execution_time_seconds_per_job=CAP,
       shots_per_circuit=SHOTS,simulator_fallback=False,no_intentional_witness_entanglement=True,
       scope='small modular arithmetic state preparation and coherence return; global witness confidence filter reported separately, not full factoring')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return block(d,'No automatic retries')
    token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
    if not token:return block(d,'Missing IBM credential')
    opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
    inst=os.getenv('IBM_QUANTUM_INSTANCE','').strip()
    if inst:opts['instance']=inst
    try:
        d['ideal']={N:ideal(N) for N in (143,91)}
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service)
        b=service.backend('ibm_fez')
        if b.configuration().simulator is not False or not b.status().operational:return block(d,'Fez unavailable')
        assert_open_plan_submission(service,b)
        ps,ranking=placements(b);d.update(backend=b.name,verified_plan='open',physical_layouts=ps,ranking=ranking,
                                           prior_empirical_sha256=sha256(PRIOR))
        ticks=round(10e-6/float(b.dt)/16)*16;d['idle_ticks']=ticks
        training=[]
        for p in ps:
            for t in (0,ticks):
                for bit in (0,1):
                    for axis in ('X','Y'):
                        training.append(dict(stage='train',name=f'train_{p}_{t}_{bit}_{axis}',placement=p,ticks=t,
                                             bit=bit,axis=axis,endpoint='ramsey',arm='identity',angles=ZERO))
        rows=submit(d,service,b,ps,training,'train')
        fits={p:dict(local=fit(rows,p,ticks),global_ref=fit(rows,p,ticks,True)) for p in ps};d['phase_fits']=fits;save(d)
        val=[]
        for p in ps:
            f=fits[p]['local'];g=fits[p]['global_ref'];pool=[x['angle'] for x in f['pooled']]
            local=[[x['angle'] for x in w] for w in f['conditional']]
            glob=[[x['angle'] for x in w] for w in g['conditional']]
            arms=[('identity',ZERO),('mean',[pool,[a+2*math.pi for a in pool]]),('local',local),
                  ('crossed',local),('global',glob),('global_single',glob)]
            # N143 is the main test, N91 is arithmetic generalization on empirical patch.
            for N in ((143,91) if p=='empirical' else (143,)):
                for endpoint in ('return','Z'):
                    for arm,angles in arms:
                        val.append(dict(stage='validate',name=f'val_{p}_{N}_{endpoint}_{arm}',placement=p,ticks=ticks,
                                        N=N,endpoint=endpoint,arm=arm,angles=angles,accept_bit=g['accept_bit']))
                    val.append(dict(stage='validate',name=f'val_{p}_{N}_{endpoint}_zero',placement=p,ticks=0,
                                    N=N,endpoint=endpoint,arm='no_feedback',angles=ZERO))
            # Independent Ramsey residual and feedback overhead, measured on both axes.
            for axis in ('X','Y'):
                for arm,angles in [('no_feedback',ZERO),('identity',ZERO),('mean',[pool,[a+2*math.pi for a in pool]]),
                                   ('local',local),('global',glob)]:
                    val.append(dict(stage='validate',name=f'residual_{p}_{axis}_{arm}',placement=p,ticks=ticks,
                                    endpoint='ramsey',axis=axis,bit=0,arm=arm,angles=angles))
                val.append(dict(stage='validate',name=f'floor_{p}_{axis}',placement=p,ticks=0,endpoint='ramsey',axis=axis,bit=0,arm='no_feedback',angles=ZERO))
                # Known +0.7 rad injection at nominal zero idle. Equal phase applied
                # to all data, inverse programmed directly or via five conditionals.
                for arm,angles in [('no_feedback',ZERO),('direct',[[-.7]*5,[-.7]*5]),
                                   ('identity',ZERO),('known_feedback',[[-.7]*5,[2*math.pi-.7]*5])]:
                    val.append(dict(stage='validate',name=f'inject_{p}_{axis}_{arm}',placement=p,ticks=0,
                                    endpoint='ramsey',axis=axis,bit=0,arm=arm,angles=angles,injection=.7))
        submit(d,service,b,ps,val,'validate')
        d['status']='MEASURED_REAL_QPU';save(d);print(json.dumps(d,default=str),flush=True);return 0
    except Exception as e:
        d.update(status='STOPPED_NO_RETRY',reason=type(e).__name__+': '+str(e)[:400]);save(d)
        print(json.dumps(d,default=str),flush=True);return 1
if __name__=='__main__':raise SystemExit(main())
