"""CCI exact matched-phase amplification with GPA, low-width hardware diagnostic.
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
OUT=Path('results/real_qpu/cci_gpa_amplification')
SHOTS=192;CAP=30

def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')
def block(d,reason):
    d.update(status='PREFLIGHT_BLOCKED',reason=reason);save(d);print(json.dumps(d,default=str),flush=True);return 1




from qiskit.quantum_info import Statevector
from qrr_cci_stateprep_global_witness import prep,polys,product,mul,fit,ideal
PRIOR=Path('results/real_qpu/cci_stateprep_global_witness/receipt_51714593938.json')
ZERO=[[2*math.pi]*5,[-2*math.pi]*5]

def marker(N):
    # Compile the high-bit equality predicate from symbolic arithmetic.
    # This is a specialized 2-variable oracle, NOT a scalable factoring oracle.
    p=[{0},{1},{2},{0}]+[set() for _ in range(4)]
    q=[{0}]+polys(N)+[set() for _ in range(4)]
    prod=product(p,q);ans={0}
    for j in range(4,8):
        eq=prod[j]^({0} if not (N>>j)&1 else set())
        ans=mul(ans,eq)
    return ans

def int_poly(terms):
    # XOR of monomials -> ordinary integer-valued polynomial on binary inputs.
    f={}
    for m in sorted(terms):
        old=f.copy();f[m]=f.get(m,0)+1
        for k,v in old.items():f[k|m]=f.get(k|m,0)-2*v
    return {k:v for k,v in f.items() if v}

def remote_cx(c,a,b,m):
    c.cx(a,m);c.cx(m,b);c.cx(a,m);c.cx(m,b)
def remote_cp(c,theta,a,b,m):
    theta=math.remainder(theta,2*math.pi)
    if abs(theta)<1e-10:return
    if abs(abs(theta)-math.pi)<1e-10:
        c.h(b);remote_cx(c,a,b,m);c.h(b);return
    c.p(theta/2,a);c.p(theta/2,b)
    remote_cx(c,a,b,m);c.p(-theta/2,b);remote_cx(c,a,b,m)

def phase_mark(c,N,theta,q):
    for mask,k in int_poly(marker(N)).items():
        if mask==0:c.global_phase+=theta*k
        elif mask in (1,2):c.p(theta*k,q[mask-1])
        else:remote_cp(c,theta*k,q[0],q[1],q[4])

def amp(c,N,q):
    # N91 has one out of four marked states; ordinary pi phases suffice.
    # N143 has two out of four; pi/2 matched reflection avoids Grover overshoot.
    # These phase choices use known benchmark marked fractions; not a blind
    # amplitude-estimation procedure. Charge every A and A^-1 to the circuit.
    theta=math.pi if N==91 else math.pi/2
    phase_mark(c,N,theta,q)
    a=prep(N)
    c.compose(a.inverse(),qubits=q[:5],inplace=True)
    c.x(q[:2]);remote_cp(c,theta,q[0],q[1],q[4]);c.x(q[:2])
    c.compose(a,qubits=q[:5],inplace=True)

def success(prob,N):
    mod=hits=0.
    for i,v in enumerate(prob):
        p=9+2*(i&3);q=1+2*((i>>2)&7)
        mod+=v*(p*q%16==N%16);hits+=v*(p*q==N)
    return float(mod),float(hits)
def ideal_amp(N):
    a=prep(N);base=success(Statevector.from_instruction(a).probabilities(),N)
    qc=a.copy();amp(qc,N,list(range(5)))
    after=success(Statevector.from_instruction(qc).probabilities(),N)
    assert abs(after[0]-1)<1e-10 and abs(after[1]-1)<1e-10,(N,base,after,marker(N))
    # Verify marker on every arithmetic-consistent candidate, independent of amplitude.
    for i in range(4):
        p=9+2*i;q=N*pow(p,-1,16)%16
        marked=sum((i&m)==m for m in marker(N))%2
        assert marked==int(p*q==N)
    return dict(initial=base,after=after,marker=sorted(marker(N)),logical_ops=dict(qc.count_ops()))

def circuit(spec):
    q=QuantumRegister(6,'q');w=ClassicalRegister(2,'w');d=ClassicalRegister(5,'d')
    c=QuantumCircuit(q,w,d)
    c.h(q[5]);c.barrier()
    if spec['endpoint']=='ramsey':
        c.h(q[:5])
        if spec['bit']:c.z(q[:5])
    else:c.compose(prep(spec['N']),qubits=q[:5],inplace=True)
    c.barrier()
    if spec['ticks']:c.delay(spec['ticks'],q,unit='dt')
    c.barrier();c.sdg(q[5]);c.h(q[5]);c.measure(q[5],w[0]);c.barrier()
    arm=spec['arm'];angles=spec['angles']
    if arm=='mean_direct':
        for i,a in enumerate(angles[0]):c.rz(a,q[i])
    elif arm!='no_feedback':
        # One branch controls all five Rz operations, not five serialized branches.
        with c.if_test((w[0],1)) as other:
            for i,a in enumerate(angles[1]):c.rz(a,q[i])
        with other:
            for i,a in enumerate(angles[0]):c.rz(a,q[i])
    c.barrier()
    if spec['endpoint']=='ramsey':
        if spec['axis']=='Y':c.sdg(q[:5])
        c.h(q[:5])
    elif spec['rounds']:amp(c,spec['N'],list(q[:5]))
    c.measure(q[:5],d)
    return c

def read(pub,m):
    ws=pub.data.w.get_bitstrings();ds=pub.data.d.get_bitstrings()
    assert len(ws)==len(ds)==SHOTS
    r=dict(m,joint_counts=dict(Counter(f'{w}:{s}' for w,s in zip(ws,ds))))
    if m['endpoint']=='factor':
        p=[0.]*32
        for s in ds:p[int(s,2)]+=1/SHOTS
        r['mod16'],r['factor_success']=success(p,m['N'])
        r['factor_pairs']={f'{9+2*(i&3)}x{1+2*(i>>2)}':round(v*SHOTS) for i,v in enumerate(p) if v and (9+2*(i&3))*(1+2*(i>>2))==m['N']}
    return r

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
        assert nbranch==(0 if m['arm'] in ('no_feedback','mean_direct') else 1),(m['name'],nbranch)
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
    d=dict(experiment='CCI_GPA_matched_phase_amplification',research_lead='Chase Lunsford / CaMaLabs',
       utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
       status='PREFLIGHT_PENDING',paid_runtime_authorized=False,max_jobs=2,max_execution_time_seconds_per_job=CAP,
       shots_per_circuit=SHOTS,simulator_fallback=False,no_postselection=True,no_intentional_witness_entanglement=True,
       scope='2-variable specialized arithmetic marker; benchmark-known marked fractions; no scalable factoring claim')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return block(d,'No automatic retries')
    token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
    if not token:return block(d,'Missing IBM credential')
    opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
    inst=os.getenv('IBM_QUANTUM_INSTANCE','').strip()
    if inst:opts['instance']=inst
    try:
        d['ideal']={N:ideal_amp(N) for N in (91,143)}
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service)
        b=service.backend('ibm_fez')
        if b.configuration().simulator is not False or not b.status().operational:return block(d,'Fez unavailable')
        assert_open_plan_submission(service,b)
        prior=json.loads(PRIOR.read_text())
        ps={'empirical':prior['physical_layouts']['empirical'][:6]}
        edges={frozenset(e) for e in b.coupling_map.get_edges()}
        p=ps['empirical']
        assert all(frozenset((p[i],p[j])) in edges for i,j in ((0,2),(1,3),(0,4),(1,4)))
        assert all(b.properties().is_qubit_operational(i) for i in p)
        d.update(backend=b.name,verified_plan='open',physical_layouts=ps,prior_empirical_sha256=sha256(PRIOR))
        delays=[round(us*1e-6/float(b.dt)/16)*16 for us in (0,5,10)]
        train=[]
        for t in delays:
            for bit in (0,1):
                for axis in ('X','Y'):
                    train.append(dict(stage='train',name=f'train_{t}_{bit}_{axis}',placement='empirical',
                                      ticks=t,bit=bit,axis=axis,endpoint='ramsey',arm='identity',angles=ZERO))
        rows=batch(d,service,b,ps,train,'train')
        fits={t:fit(rows,'empirical',t,True) for t in delays};d['phase_fits']=fits;save(d)
        val=[]
        for N in (91,143):
            for t in delays:
                f=fits[t];pool=[x['angle'] for x in f['pooled']]
                glob=[[x['angle'] for x in w] for w in f['conditional']]
                arms=[('no_feedback',ZERO),('identity',ZERO),('mean_direct',[pool,pool]),
                      ('mean_matched',[pool,[x+2*math.pi for x in pool]]),('gpa',glob)]
                for rd in (0,1):
                    for arm,angles in arms:
                        val.append(dict(stage='validate',name=f'val_{N}_{t}_{rd}_{arm}',placement='empirical',
                                        ticks=t,N=N,rounds=rd,endpoint='factor',arm=arm,angles=angles))
        batch(d,service,b,ps,val,'validate')
        d['status']='MEASURED_REAL_QPU';save(d);print(json.dumps(d,default=str),flush=True);return 0
    except Exception as e:
        d.update(status='STOPPED_NO_RETRY',reason=type(e).__name__+': '+str(e)[:400]);save(d)
        print(json.dumps(d,default=str),flush=True);return 1
if __name__=='__main__':raise SystemExit(main())
