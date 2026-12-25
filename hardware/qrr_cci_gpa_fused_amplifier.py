"""CCI fused arithmetic subspace amplifier and GPA boundary experiment.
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
OUT=Path('results/real_qpu/cci_gpa_fused_amplifier')
SHOTS=192;CAP=30

def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')
def block(d,reason):
    d.update(status='PREFLIGHT_BLOCKED',reason=reason);save(d);print(json.dumps(d,default=str),flush=True);return 1





from qiskit.quantum_info import Statevector
from qrr_cci_gpa_amplification import prep,polys,marker,int_poly,amp,phase_mark,remote_cp,success,fit,read
import itertools
PRIOR=Path('results/real_qpu/cci_gpa_amplification/receipt_51738850181.json')
ZERO=[[2*math.pi]*5,[-2*math.pi]*5]

def theta(N):return math.pi if N==91 else math.pi/2

def clean_cp(c,t,a,b,m):
    # Exact CP on the subspace m=0. The borrowed parity bit is restored.
    t=math.remainder(t,2*math.pi)
    if abs(t)<1e-10:return
    c.p(t/2,a);c.p(t/2,b)
    c.cx(a,m);c.cx(b,m);c.p(-t/2,m);c.cx(b,m);c.cx(a,m)

def mark(c,N,q,mode):
    t=theta(N)
    if mode=='fused' and marker(N) in polys(N):
        c.p(t,q[2+polys(N).index(marker(N))]);return
    for mask,k in int_poly(marker(N)).items():
        if mask==0:c.global_phase+=t*k
        elif mask in (1,2):c.p(t*k,q[mask-1])
        elif mode=='direct':c.cp(t*k,q[0],q[1])
        elif mode=='late':clean_cp(c,t*k,q[0],q[1],q[4])
        else:remote_cp(c,t*k,q[0],q[1],q[4])

def reflect(c,N,q,mode):
    c.x(q[:2])
    if mode=='direct':c.cp(theta(N),q[0],q[1])
    else:clean_cp(c,theta(N),q[0],q[1],q[4])
    c.x(q[:2])

def quotient(N,mode):
    # Reversible q reconstruction from p, not a factor answer lookup.
    c=QuantumCircuit(5)
    for i,terms in enumerate(polys(N),2):
        if mode=='direct' and i==4 and {1,2}<=terms:
            # p0--p1 and p0--q2: compute parity with 3 adjacent CXs.
            c.cx(1,0);c.cx(0,4);c.cx(1,0)
            terms=terms-{1,2}
        for m in sorted(terms):
            if m==0:c.x(i)
            elif m in (1,2):c.cx(m-1,i)
            else:raise ValueError('unsupported nonaffine benchmark')
    return c

def unitary(N,mode):
    c=QuantumCircuit(5);q=list(range(5));a=prep(N)
    if mode=='baseline':
        c.compose(a,inplace=True);amp(c,N,q)
    elif mode=='fused':
        c.compose(a,inplace=True);mark(c,N,q,mode);c.compose(a.inverse(),inplace=True)
        reflect(c,N,q,mode);c.compose(a,inplace=True)
    else:
        c.h(q[:2]);mark(c,N,q,mode);c.h(q[:2]);reflect(c,N,q,mode);c.h(q[:2])
        c.compose(quotient(N,mode),inplace=True)
    return c

def check_ideal(N):
    ref=Statevector.from_instruction(unitary(N,'baseline'))
    out={}
    for mode in ('baseline','fused','late','direct'):
        c=unitary(N,mode);v=Statevector.from_instruction(c)
        overlap=abs(ref.inner(v))**2;mod,hit=success(v.probabilities(),N)
        assert abs(overlap-1)<1e-10 and abs(hit-1)<1e-10,(N,mode,overlap,hit)
        out[mode]=dict(overlap=overlap,success=hit,twoq=sum(len(i.qubits)==2 for i in c.data),depth=c.depth())
    # Stronger fused check: identical action on each encoded basis state,
    # up to a shared global phase. Test all four columns, not just |++>.
    phases=[]
    for i in range(4):
        a=QuantumCircuit(5)
        for j in (0,1):
            if (i>>j)&1:a.x(j)
        a.compose(quotient(N,'late'),inplace=True)
        base=a.copy();amp(base,N,list(range(5)))
        fuse=a.copy();mark(fuse,N,list(range(5)),'fused');fuse.compose(prep(N).inverse(),inplace=True)
        reflect(fuse,N,list(range(5)),'fused');fuse.compose(prep(N),inplace=True)
        x=Statevector.from_instruction(base).inner(Statevector.from_instruction(fuse))
        assert abs(abs(x)-1)<1e-10
        phases.append(x)
    assert max(abs(x-phases[0]) for x in phases)<1e-10
    return out

def direct_layout(b,pinned):
    g={i:set() for i in range(b.num_qubits)}
    for i,j in b.coupling_map.get_edges():g[i].add(j);g[j].add(i)
    props=b.properties(refresh=True);cache={}
    def quality(i):
        if i not in cache:
            try:
                if not props.is_qubit_operational(i):raise ValueError('disabled')
                x=float(props.readout_error(i))+10e-6/float(props.t2(i))
                if not math.isfinite(x):raise ValueError('invalid calibration')
                cache[i]=x
            except Exception as exc:
                if not isinstance(exc,(ValueError,ZeroDivisionError,TypeError,KeyError,AttributeError)) and type(exc).__name__!='BackendPropertyError':raise
                cache[i]=None
        return cache[i]
    def ge(i,j):
        for name in ('cz','ecr','cx'):
            for e in ((i,j),(j,i)):
                try:
                    x=b.target[name][e].error
                    if x is not None:return float(x)
                except (KeyError,TypeError,AttributeError):pass
        return None
    rows=[]
    for p0 in g:
        for p1 in g[p0]:
            for q0,q2 in itertools.permutations(sorted(g[p0]-{p1}),2):
                for q1 in g[p1]-{p0,q0,q2}:
                    data=[p0,p1,q0,q1,q2]
                    for w in set().union(*(g[i] for i in data))-set(data):
                        p=data+[w]
                        values=[quality(i) for i in p]
                        es=[ge(p[i],p[j]) for i,j in ((0,1),(0,2),(1,3),(0,4))]
                        if any(v is None for v in values+es):continue
                        score=sum(values)+2*sum(es)+.08*(6-len(set(p)&set(pinned)))
                        rows.append((score,p))
    if not rows:raise RuntimeError('No calibrated direct-edge layout')
    return min(rows)[1]

def feedback(c,q,w,idx,arm,angles):
    c.sdg(q[5]);c.h(q[5]);c.measure(q[5],w[idx]);c.barrier()
    if arm=='mean_direct':
        for i,a in enumerate(angles[0]):c.rz(a,q[i])
    elif arm!='no_feedback':
        with c.if_test((w[idx],1)) as other:
            for i,a in enumerate(angles[1]):c.rz(a,q[i])
        with other:
            for i,a in enumerate(angles[0]):c.rz(a,q[i])
    c.barrier()

def circuit(s):
    q=QuantumRegister(6,'q');w=ClassicalRegister(2,'w');d=ClassicalRegister(5,'d')
    c=QuantumCircuit(q,w,d);c.h(q[5]);c.barrier()
    mode=s.get('mode','baseline');arm=s['arm'];split=s.get('split',False)
    if s['endpoint']=='ramsey':
        c.h(q[:5])
        if s['bit']:c.z(q[:5])
    elif mode in ('baseline','fused'):c.compose(prep(s['N']),qubits=q[:5],inplace=True)
    else:c.h(q[:2])
    c.barrier()
    if s['ticks']:c.delay(s['ticks']//2 if split else s['ticks'],q,unit='dt')
    c.barrier();feedback(c,q,w,0,arm,s['angles'])
    if s['endpoint']=='ramsey':
        if s['axis']=='Y':c.sdg(q[:5])
        c.h(q[:5])
    elif mode=='baseline':amp(c,s['N'],list(q[:5]))
    elif mode=='fused':
        N=s['N'];mark(c,N,q,mode);c.compose(prep(N).inverse(),qubits=q[:5],inplace=True)
        if split:
            # Recycle the same witness, test a second phase correction at the
            # arithmetic boundary. Second idle and feedback cost are explicit.
            c.reset(q[5]);c.h(q[5]);c.barrier()
            c.delay(s['ticks']-s['ticks']//2,q,unit='dt');c.barrier()
            feedback(c,q,w,1,arm,s['angles'])
        reflect(c,N,q,mode);c.compose(prep(N),qubits=q[:5],inplace=True)
    else:
        N=s['N'];mark(c,N,q,mode);c.h(q[:2]);reflect(c,N,q,mode);c.h(q[:2])
        c.compose(quotient(N,mode),qubits=q[:5],inplace=True)
    c.measure(q[:5],d);return c
def batch(d,service,b,ps,specs,stage):
    prov=snapshot(b,OUT,stage);d[stage+'_calibration']=prov
    rows=[];cs=[]
    random.Random(20261225+len(specs)).shuffle(specs)
    for m in specs:
        p=ps[m['placement']]
        logical=attach(circuit(m),prov)
        isa=attach(generate_preset_pass_manager(backend=b,optimization_level=0,initial_layout=p,seed_transpiler=2075).run(logical),prov)
        two=0
        for inst in isa.data:
            if len(inst.qubits)==2 and inst.operation.name!='barrier':
                two+=1
                assert p[5] not in [isa.find_bit(q).index for q in inst.qubits],'Witness entangled'
        nbranch=sum(i.operation.name=='if_else' for i in isa.data)
        assert nbranch==(0 if m['arm'] in ('no_feedback','mean_direct') else (2 if m.get('split') else 1)),(m['name'],nbranch)
        assert two<=40 and isa.depth()<=250,(m['name'],two,isa.depth())
        for label,qc in [('logical',logical),('native',isa)]:
            with (OUT/f"{m['name']}_{label}.qpy").open('wb') as f:qpy.dump(qc,f)
        rows.append(dict(m,physical=p,native_twoq=two,depth=isa.depth(),feedback_branches=nbranch));cs.append(isa)
    d[stage+'_preflight']=rows;d['circuit_sha256']={p.name:sha256(p) for p in OUT.glob('*.qpy')};save(d)
    sampler=SamplerV2(mode=b,options={'max_execution_time':CAP,'dynamical_decoupling':{'enable':False},'twirling':{'enable_gates':False,'enable_measure':False}})
    assert assert_open_plan_submission(service,b)['open_plan_verified']
    d['status']=stage.upper()+'_SUBMISSION_ATTEMPT';save(d)
    job=sampler.run(cs,shots=SHOTS);d[stage+'_job_id']=job.job_id();save(d)
    print(json.dumps(dict(stage=stage,job_id=job.job_id())),flush=True)
    result=job.result(timeout=600);assert len(result)==len(cs)
    out=[read(p,m) for p,m in zip(result,rows)];d[stage+'_results']=out;save(d)
    try:d[stage+'_usage']=job.metrics().get('usage')
    except Exception:pass
    print(json.dumps(dict(stage=stage,results=out),default=str),flush=True)
    return out


def main():
    d=dict(experiment='CCI_GPA_fused_amplifier',research_lead='Chase Lunsford / CaMaLabs',
       utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
       status='PREFLIGHT_PENDING',paid_runtime_authorized=False,max_jobs=2,max_execution_time_seconds_per_job=CAP,
       shots_per_circuit=SHOTS,simulator_fallback=False,no_postselection=True,no_intentional_witness_entanglement=True,
       scope='specialized arithmetic marker and known benchmark phase; fused checked on encoded subspace, late quotient delays entanglement until readout')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return block(d,'No automatic retries')
    token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
    if not token:return block(d,'Missing IBM credential')
    opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
    inst=os.getenv('IBM_QUANTUM_INSTANCE','').strip()
    if inst:opts['instance']=inst
    try:
        d['ideal']={N:check_ideal(N) for N in (91,143)}
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service)
        b=service.backend('ibm_fez')
        if b.configuration().simulator is not False or not b.status().operational:return block(d,'Fez unavailable')
        assert_open_plan_submission(service,b)
        p=json.loads(PRIOR.read_text())['physical_layouts']['empirical']
        ps={'empirical':p,'direct':direct_layout(b,p)}
        d.update(backend=b.name,verified_plan='open',physical_layouts=ps,prior_empirical_sha256=sha256(PRIOR))
        delays=[round(us*1e-6/float(b.dt)/16)*16 for us in (0,5,10)]
        train=[]
        for placement in ps:
            for t in delays:
                for bit in (0,1):
                    for axis in ('X','Y'):
                        train.append(dict(stage='train',name=f'train_{placement}_{t}_{bit}_{axis}',placement=placement,
                                      ticks=t,bit=bit,axis=axis,endpoint='ramsey',arm='identity',angles=ZERO))
        rows=batch(d,service,b,ps,train,'train')
        fits={p:{t:fit(rows,p,t,True) for t in delays} for p in ps};d['phase_fits']=fits;save(d)
        val=[]
        for N in (91,143):
            for mode in ('baseline','fused','late','direct'):
                p='direct' if mode=='direct' else 'empirical'
                for t in (delays[0],delays[2]):
                    f=fits[p][t];pool=[x['angle'] for x in f['pooled']]
                    glob=[[x['angle'] for x in w] for w in f['conditional']]
                    arms=[('no_feedback',ZERO),('identity',ZERO),('mean_direct',[pool,pool]),
                          ('mean_matched',[pool,[a+2*math.pi for a in pool]]),('gpa',glob)]
                    for arm,angles in arms:
                        val.append(dict(stage='validate',name=f'val_{N}_{mode}_{t}_{arm}',placement=p,
                                ticks=t,N=N,rounds=1,mode=mode,endpoint='factor',arm=arm,angles=angles))
            # Equal programmed delay split across two distinct arithmetic boundaries.
            f=fits['empirical'][delays[1]];pool=[x['angle'] for x in f['pooled']]
            glob=[[x['angle'] for x in w] for w in f['conditional']]
            for arm,angles in [('identity',ZERO),('mean_matched',[pool,[a+2*math.pi for a in pool]]),('gpa',glob)]:
                val.append(dict(stage='validate',name=f'val_{N}_fused_split_{arm}',placement='empirical',
                                ticks=2*delays[1],N=N,rounds=1,mode='fused',split=True,endpoint='factor',arm=arm,angles=angles))
        batch(d,service,b,ps,val,'validate')
        d['status']='MEASURED_REAL_QPU';save(d);print(json.dumps(d,default=str),flush=True);return 0
    except Exception as e:
        d.update(status='STOPPED_NO_RETRY',reason=type(e).__name__+': '+str(e)[:400]);save(d)
        print(json.dumps(d,default=str),flush=True);return 1
if __name__=='__main__':raise SystemExit(main())
