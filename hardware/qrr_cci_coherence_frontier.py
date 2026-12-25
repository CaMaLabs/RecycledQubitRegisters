"""CCI coherence preservation frontier: intact arithmetic preparation across widths.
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
OUT=Path('results/real_qpu/cci_coherence_frontier')
SHOTS=192;CAP=30

def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')
def block(d,reason):
    d.update(status='PREFLIGHT_BLOCKED',reason=reason);save(d);print(json.dumps(d,default=str),flush=True);return 1




from qiskit.quantum_info import Statevector
from qrr_cci_stateprep_global_witness import mul,product
PRIOR=Path('results/real_qpu/cci_gpa_fused_amplifier/receipt_51740718916.json')
CASES=[(143,4),(899,5),(209,5),(1517,6),(1591,6)]
PREP_CAP=36
ZERO=2*math.pi

def polys(N,w):
    m=w-2
    p=[{0}]+[{1<<i} for i in range(m)]+[{0}]
    q=[{0}]+[set() for _ in range(w-1)]
    for k in range(1,w):q[k]=product(p,q)[k]^({0} if (N>>k)&1 else set())
    return q[1:]
def prep(N,w):
    m=w-2;n=2*w-3;c=QuantumCircuit(n,name=f'CCI_intact_{N}')
    c.h(range(m))
    for k,terms in enumerate(polys(N,w),m):
        for mask in sorted(terms):
            controls=[i for i in range(m) if mask>>i&1]
            if not controls:c.x(k)
            elif len(controls)==1:c.cx(controls[0],k)
            elif len(controls)==2:c.ccx(*controls,k)
            else:c.mcx(controls,k)
    return c
def decode(i,w):
    m=w-2
    return (1<<(w-1))+1+2*(i&((1<<m)-1)),1+2*(i>>m)
def ideal(N,w):
    c=prep(N,w);v=Statevector.from_instruction(c)
    valid=factor=0.
    for i,p in enumerate(v.probabilities()):
        a,b=decode(i,w);valid+=p*(a*b%(1<<w)==N%(1<<w));factor+=p*(a*b==N)
    assert abs(valid-1)<1e-10
    assert abs(Statevector.from_instruction(c.compose(c.inverse())).probabilities()[0]-1)<1e-10
    # All candidate amplitudes equal, no secret factors in the prep.
    assert sum(v.probabilities()>1e-10)==1<<(w-2)
    return dict(mod_valid=valid,factor_success=factor,logical_ops=dict(c.count_ops()),data_qubits=c.num_qubits,
                logical_depth=c.depth(),polys=[sorted(x) for x in polys(N,w)])

def native_stats(c):
    two=sum(len(i.qubits)==2 and i.operation.name!='barrier' for i in c.data)
    used=sorted({c.find_bit(q).index for i in c.data if i.operation.name!='barrier' for q in i.qubits})
    return two,c.depth(),used

def get_layout(c):
    a=list(c.layout.initial_index_layout(filter_ancillas=True))
    z=list(c.layout.final_index_layout(filter_ancillas=True))
    assert len(a)==len(z)
    return a,z

def placements(b):
    rows={};circs={}
    g={i:set() for i in range(b.num_qubits)}
    for i,j in b.coupling_map.get_edges():g[i].add(j);g[j].add(i)
    props=b.properties(refresh=True)
    prior=json.loads(PRIOR.read_text())['physical_layouts']['empirical']
    cache={}
    def quality(i):
        if i not in cache:
            try:
                if not props.is_qubit_operational(i):raise ValueError('disabled')
                x=float(props.readout_error(i))+10e-6/float(props.t2(i))
                if not math.isfinite(x):raise ValueError('invalid calibration')
                cache[i]=x
            except Exception as e:
                if not isinstance(e,(ValueError,TypeError,KeyError,ZeroDivisionError,AttributeError)) and type(e).__name__!='BackendPropertyError':raise
                cache[i]=None
        return cache[i]
    for N,w in CASES:
        a=prep(N,w);n=a.num_qubits
        pin=prior[:5]
        while len(pin)<n:
            ns=set().union(*(g[i] for i in pin))-set(pin)
            good=[i for i in ns if quality(i) is not None]
            if not good:break
            pin.append(min(good,key=lambda i:(quality(i),i)))
        specs=[('intact_baseline',1,2075,pin)] if len(pin)==n else []
        specs += [('cci_t',3,seed,None) for seed in (2075,2076,2077)]
        candidates=[]
        for mode,level,seed,layout in specs:
            try:
                pm=generate_preset_pass_manager(backend=b,optimization_level=level,initial_layout=layout,seed_transpiler=seed)
                c=pm.run(a);two,depth,used=native_stats(c);ini,fin=get_layout(c)
                assert len(ini)==n and len(fin)==n
                active=set(used)|set(ini)|set(fin)
                ws=set().union(*(g[i] for i in fin))-active
                ws=[i for i in ws if quality(i) is not None]
                witness=min(ws,key=lambda i:(quality(i),i)) if ws else None
                aux=sorted(active-set(ini))
                row=dict(N=N,width=w,mode=mode,seed=seed,level=level,initial=ini,final=fin,witness=witness,
                         prep_twoq=two,prep_depth=depth,used=sorted(active),return_aux=aux,
                         feasible=two<=PREP_CAP and depth<=150 and witness is not None and all(quality(i) is not None for i in active))
                candidates.append((row,c))
            except Exception as e:
                rows[f'{N}_{mode}_{seed}_compile_error']=dict(N=N,width=w,mode=mode,seed=seed,error=type(e).__name__+': '+str(e)[:250])
        for mode in ('intact_baseline','cci_t'):
            group=[x for x in candidates if x[0]['mode']==mode]
            if not group:continue
            feasible=[x for x in group if x[0]['feasible']]
            row,c=min(feasible or group,key=lambda x:(x[0]['prep_twoq'],x[0]['prep_depth'],x[0]['seed']))
            key=f'{N}_{mode}';rows[key]=row
            if row['feasible']:circs[key]=c
        rows[f'{N}_search']=[row for row,_ in candidates]
    return rows,circs

def build(b,meta,fwd,s):
    n=2*meta['width']-3;num=b.num_qubits
    q=QuantumRegister(num,'physical');w=ClassicalRegister(1,'w');d=ClassicalRegister(n,'d')
    auxlist=meta['return_aux'] if s['endpoint']=='return' else []
    regs=[q,w,d]
    if auxlist:regs.append(ClassicalRegister(len(auxlist),'aux'))
    c=QuantumCircuit(*regs);fin=meta['final'];ini=meta['initial'];wi=meta['witness']
    assert wi not in meta['used']
    if s['endpoint']=='ramsey':
        c.h([q[i] for i in fin])
        if s['bit']:c.z([q[i] for i in fin])
    else:c.compose(fwd,qubits=list(q),inplace=True)
    # Prepare the isolated reference at the exact arithmetic boundary so
    # calibration probes and protected states share the same sensing window.
    if s['arm']!='bare':c.h(q[wi])
    active=[q[i] for i in sorted(set(meta['used'])|{wi})]
    c.barrier(active)
    if s['ticks']:c.delay(s['ticks'],active,unit='dt')
    c.barrier(active)
    if s['arm']!='bare':c.sdg(q[wi]);c.h(q[wi]);c.measure(q[wi],w[0]);c.barrier(active)
    arm=s['arm'];angles=s.get('angles')
    if arm=='mean_direct':
        for i,a in zip(fin,angles[0]):c.rz(a,q[i])
    elif arm not in ('none','bare'):
        with c.if_test((w[0],1)) as otherwise:
            for i,a in zip(fin,angles[1]):c.rz(a,q[i])
        with otherwise:
            for i,a in zip(fin,angles[0]):c.rz(a,q[i])
    c.barrier(active)
    if s['endpoint']=='ramsey':
        if s['axis']=='Y':c.sdg([q[i] for i in fin])
        c.h([q[i] for i in fin]);readout=fin
    elif s['endpoint']=='return':
        c.compose(fwd.inverse(),qubits=list(q),inplace=True);readout=ini
    else:readout=fin
    c.measure([q[i] for i in readout],d)
    if auxlist:c.measure([q[i] for i in auxlist],regs[-1])
    return c

def fit(rows,key,t,n):
    def moment(axis,w,i):
        tot=count=0
        for r in rows:
            if (r['placement'],r['ticks'],r['axis'])!=(key,t,axis):continue
            for k,v in r['joint_counts'].items():
                a,s=k.split(':')
                if w is not None and int(a)!=w:continue
                count+=v;tot+=v*(1 if int(s[n-1-i])==r['bit'] else -1)
        return (tot/count if count else 0,count)
    def est(w,i,fallback=0):
        x,nx=moment('X',w,i);y,ny=moment('Y',w,i);mag=math.hypot(x,y);ok=min(nx,ny)>=48 and mag>=.2
        return dict(angle=-math.atan2(y,x) if ok else fallback,magnitude=mag,x=x,y=y,nx=nx,ny=ny,reliable=ok)
    pool=[est(None,i) for i in range(n)]
    return dict(pooled=pool,conditional=[[est(w,i,pool[i]['angle']) for i in range(n)] for w in (0,1)])

def read(pub,s,meta):
    ds=pub.data.d.get_bitstrings();ws=['0']*SHOTS if s['arm']=='bare' else pub.data.w.get_bitstrings();assert len(ws)==len(ds)==SHOTS
    r=dict(s,joint_counts=dict(Counter(f'{w}:{d}' for w,d in zip(ws,ds))))
    if s['endpoint']=='return':
        good=[not int(x,2) for x in ds]
        if meta['return_aux']:
            aux=pub.data.aux.get_bitstrings();good=[a and not int(b,2) for a,b in zip(good,aux)]
            r['aux_zero']=sum(not int(x,2) for x in aux)/SHOTS
        r['strict_return']=sum(good)/SHOTS
        r['data_return']=sum(not int(x,2) for x in ds)/SHOTS
    elif s['endpoint']=='Z':
        pairs=[decode(int(x,2),meta['width']) for x in ds]
        r['mod_valid']=sum(a*b%(1<<meta['width'])==meta['N']%(1<<meta['width']) for a,b in pairs)/SHOTS
        r['factor_success']=sum(a*b==meta['N'] for a,b in pairs)/SHOTS
    return r

def submit(d,service,b,meta,fwds,specs,stage):
    if not specs:raise RuntimeError('All preflights blocked')
    prov=snapshot(b,OUT,stage);d[stage+'_calibration']=prov
    rows=[];cs=[];skips=[]
    random.Random(3841+len(specs)).shuffle(specs)
    for s in specs:
        key=s['placement'];m=meta[key]
        try:
            logical=attach(build(b,m,fwds[key],s),prov)
            # The arithmetic circuit is already physically routed. Freeze
            # physical index mapping to keep witness and calibration aligned.
            pm=generate_preset_pass_manager(backend=b,initial_layout=list(range(b.num_qubits)),
                optimization_level=0,routing_method='none',seed_transpiler=2075)
            isa=attach(pm.run(logical),prov)
            two,depth,used=native_stats(isa)
            for inst in isa.data:
                if len(inst.qubits)==2 and inst.operation.name!='barrier':
                    assert m['witness'] not in [isa.find_bit(q).index for q in inst.qubits]
            assert two<=2*PREP_CAP and depth<=340,(two,depth)
            assert sum(i.operation.name=='if_else' for i in isa.data)==(0 if s['arm'] in ('none','bare','mean_direct') else 1)
            for label,qc in [('logical',logical),('native',isa)]:
                with (OUT/f"{s['name']}_{label}.qpy").open('wb') as f:qpy.dump(qc,f)
            rows.append(dict(s,native_twoq=two,depth=depth));cs.append(isa)
        except Exception as e:
            skips.append(dict(s,reason=type(e).__name__+': '+str(e)[:250]))
    d[stage+'_preflight']=rows;d[stage+'_skipped']=skips
    d['circuit_sha256']={p.name:sha256(p) for p in OUT.glob('*.qpy')};save(d)
    if not cs:raise RuntimeError(f'All {stage} circuits blocked: {skips[:1]}')
    sampler=SamplerV2(mode=b,options={'max_execution_time':CAP,'dynamical_decoupling':{'enable':False},
        'twirling':{'enable_gates':False,'enable_measure':False}})
    assert assert_open_plan_submission(service,b)['open_plan_verified']
    d['status']=stage.upper()+'_SUBMISSION_ATTEMPT';save(d)
    job=sampler.run(cs,shots=SHOTS);d[stage+'_job_id']=job.job_id();save(d)
    print(json.dumps(dict(stage=stage,job_id=job.job_id())),flush=True)
    result=job.result(timeout=600);assert len(result)==len(cs)
    out=[read(p,s,meta[s['placement']]) for p,s in zip(result,rows)]
    d[stage+'_results']=out;save(d)
    print(json.dumps(dict(stage=stage,results=out),default=str),flush=True)
    return out

def main():
    d=dict(experiment='CCI_intact_coherence_frontier',research_lead='Chase Lunsford / CaMaLabs',
      utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
      status='PREFLIGHT_PENDING',paid_runtime_authorized=False,max_jobs=2,max_execution_time_seconds_per_job=CAP,
      shots_per_circuit=SHOTS,simulator_fallback=False,no_postselection=True,no_intentional_witness_entanglement=True,
      prep_twoq_cap=PREP_CAP,scope='intact arithmetic preparation; inverse echo proxy not tomography; no factor amplification or compiled answer marker')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return block(d,'No automatic retries')
    token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
    if not token:return block(d,'Missing IBM credential')
    opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
    inst=os.getenv('IBM_QUANTUM_INSTANCE','').strip()
    if inst:opts['instance']=inst
    try:
        d['ideal']={N:ideal(N,w) for N,w in CASES}
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service)
        b=service.backend('ibm_fez')
        if b.configuration().simulator is not False or not b.status().operational:return block(d,'Fez unavailable')
        assert_open_plan_submission(service,b)
        meta,fwds=placements(b);d['placements']=meta;d['prior_empirical_sha256']=sha256(PRIOR);save(d)
        print(json.dumps(dict(placements=meta),default=str),flush=True)
        t=round(10e-6/float(b.dt)/16)*16;d['idle_ticks']=t
        training=[]
        for key in fwds:
            n=2*meta[key]['width']-3
            for bit in (0,1):
                for axis in ('X','Y'):
                    training.append(dict(name=f'train_{key}_{bit}_{axis}',placement=key,ticks=t,bit=bit,axis=axis,
                        endpoint='ramsey',arm='identity',angles=[[ZERO]*n,[-ZERO]*n]))
        rows=submit(d,service,b,meta,fwds,training,'train')
        fits={}
        for key in fwds:
            rr=[r for r in rows if r['placement']==key]
            if len(rr)==4:fits[key]=fit(rows,key,t,2*meta[key]['width']-3)
        d['phase_fits']=fits;save(d)
        val=[]
        for key in fwds:
            n=2*meta[key]['width']-3
            for endpoint in ('Z','return'):
                val.append(dict(name=f'val_{key}_{endpoint}_zero',placement=key,ticks=0,endpoint=endpoint,arm='bare'))
                val.append(dict(name=f'val_{key}_{endpoint}_none',placement=key,ticks=t,endpoint=endpoint,arm='none'))
                if endpoint=='return':
                    val.append(dict(name=f'val_{key}_{endpoint}_bare_delay',placement=key,ticks=t,endpoint=endpoint,arm='bare'))
                    val.append(dict(name=f'val_{key}_{endpoint}_identity',placement=key,ticks=t,endpoint=endpoint,arm='identity',angles=[[ZERO]*n,[-ZERO]*n]))
                if key in fits:
                    f=fits[key];pool=[x['angle'] for x in f['pooled']]
                    glob=[[x['angle'] for x in a] for a in f['conditional']]
                    for arm,angles in [('mean_direct',[pool,pool]),('mean_matched',[pool,[a+2*math.pi for a in pool]]),('gpa',glob)]:
                        if endpoint=='Z' and arm!='gpa':continue
                        val.append(dict(name=f'val_{key}_{endpoint}_{arm}',placement=key,ticks=t,endpoint=endpoint,arm=arm,angles=angles))
        submit(d,service,b,meta,fwds,val,'validate')
        d['status']='MEASURED_REAL_QPU';save(d);print(json.dumps(d,default=str),flush=True);return 0
    except Exception as e:
        d.update(status='STOPPED_NO_RETRY',reason=type(e).__name__+': '+str(e)[:400]);save(d)
        print(json.dumps(d,default=str),flush=True);return 1
if __name__=='__main__':raise SystemExit(main())
