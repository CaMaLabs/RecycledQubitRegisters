"""Matched-domain CCI versus Grover; actual Fez, no postselection.
Symbolic ANF compilation is charged and explicitly not a scalable oracle claim.
"""
import os,json,math,random,time
from pathlib import Path
from datetime import datetime,timezone
from qiskit import QuantumCircuit,qpy
from qiskit.quantum_info import Statevector
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission
from qrr_hardware_provenance import snapshot,attach,sha256
from qrr_cci_topology_carry_reuse import prep,polys,decode,native_stats
from qrr_cci_stateprep_global_witness import product,mul
OUT=Path('results/real_qpu/cci_grover_matched_domain')
CASES=[(21,3),(91,4),(143,4)]
SHOTS=256;CAP=30;TWO_CAP=120;DEPTH_CAP=340

def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')
def oracle(N,w,projected):
    m=w-2
    p=[{0}]+[{1<<i} for i in range(m)]+[{0}]+[set() for _ in range(w)]
    q=([{0}]+polys(N,w) if projected else [{0}]+[{1<<(m+i)} for i in range(w-1)])+[set() for _ in range(w)]
    pp=product(p,q);f={0}
    for k in range(2*w):
        f=mul(f,pp[k]^({0} if not (N>>k)&1 else set()))
    return f

def integer_poly(terms):
    f={}
    for m in sorted(terms):
        old=f.copy();f[m]=f.get(m,0)+1
        for k,v in old.items():f[k|m]=f.get(k|m,0)-2*v
    return {k:v for k,v in f.items() if v}

def monomial(c,mask,theta):
    t=math.remainder(theta,2*math.pi)
    if abs(t)<1e-10:return
    ix=[i for i in range(c.num_qubits) if mask>>i&1]
    if not ix:c.global_phase+=t
    elif len(ix)==1:c.p(t,ix[0])
    elif len(ix)==2:c.cp(t,*ix)
    else:c.mcp(t,ix[:-1],ix[-1])

def mark(c,f,theta):
    if abs(theta-math.pi)<1e-10:
        for mask in sorted(f):monomial(c,mask,theta)
    else:
        for mask,k in integer_poly(f).items():monomial(c,mask,theta*k)

def build(N,w,arm,r,theta,f):
    n=2*w-3;m=w-2
    A=QuantumCircuit(n)
    if arm=='grover':A.h(range(n))
    else:A=prep(N,w)
    c=A.copy()
    active=list(range(n if arm=='grover' else m))
    for _ in range(r):
        mark(c,f,theta)
        c.compose(A.inverse(),inplace=True)
        c.x(active);monomial(c,sum(1<<i for i in active),theta);c.x(active)
        c.compose(A,inplace=True)
    return c

def success(p,N,w):
    return float(sum(v for i,v in enumerate(p) if math.prod(decode(i,w))==N))
def verify_and_build():
    rows=[]
    for N,w in CASES:
        n=2*w-3;m=w-2
        t=time.perf_counter();full=oracle(N,w,False);full_time=time.perf_counter()-t
        t=time.perf_counter();projected=oracle(N,w,True);proj_time=time.perf_counter()-t
        def val(f,x):return sum((x&mask)==mask for mask in f)%2
        for x in range(1<<n):
            assert val(full,x)==(math.prod(decode(x,w))==N),(N,x,full)
            a,b=decode(x,w)
            if a*b%(1<<w)==N%(1<<w):
                assert val(projected,x)==val(full,x)
        pg=sum(val(full,x) for x in range(1<<n))/(1<<n)
        pc=sum(val(projected,x) for x in range(1<<m))/(1<<m)
        opt=max(0,round(math.pi/(4*math.asin(math.sqrt(pg)))-.5))
        specs=[('grover',0,math.pi),('grover',1,math.pi),('grover',opt,math.pi),
               ('cci_full',0,math.pi),('cci_full',1,math.pi),
               ('cci_projected',1,math.pi),('cci_projected',1,math.pi if pc==.25 else math.pi/2)]
        for arm,r,theta in dict.fromkeys(specs):
            f=projected if arm=='cci_projected' else full
            c=build(N,w,arm,r,theta,f)
            p=success(Statevector.from_instruction(c).probabilities(),N,w)
            if theta==math.pi:
                p0=pg if arm=='grover' else pc
                assert abs(p-math.sin((2*r+1)*math.asin(math.sqrt(p0)))**2)<1e-8,(N,arm,r,p)
            else:assert abs(p-1)<1e-8,(N,arm,r,p,pc)
            name=f'N{N}_{arm}_{r}_{"pi" if theta==math.pi else "halfpi"}'
            s=dict(name=name,N=N,width=w,arm=arm,rounds=r,theta=theta,ideal_success=p,
                domain_size=1<<n,conditioned_size=1<<m,marked_fraction_full=pg,marked_fraction_conditioned=pc,
                oracle_monomials=len(f),oracle_compile_seconds=proj_time if arm=='cci_projected' else full_time,
                logical_ops=dict(c.count_ops()),logical_depth=c.depth(),known_fraction_phase_choice=theta!=math.pi or (arm=='grover' and r==opt and r>1))
            rows.append((s,c))
    return rows

def main():
    d=dict(experiment='CCI_Grover_matched_domain',research_lead='Chase Lunsford / CaMaLabs',
        utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
        status='PREFLIGHT_PENDING',paid_runtime_authorized=False,simulator_fallback=False,no_postselection=True,
        max_jobs=1,max_execution_time_seconds_per_job=CAP,shots_per_circuit=SHOTS,native_twoq_cap=TWO_CAP,
        comparison='Same public p/q domains; full arithmetic marker in both control arms; projected specialized CCI marker reported separately; known benchmark marked fractions set optimal round count and matched phase; no asymptotic claim.')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return 1
    try:
        rows=verify_and_build()
        d['ideal']=[s for s,c in rows];save(d)
        token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
        if not token:raise RuntimeError('Missing IBM credential')
        opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
        if os.getenv('IBM_QUANTUM_INSTANCE','').strip():opts['instance']=os.getenv('IBM_QUANTUM_INSTANCE').strip()
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service)
        b=service.backend('ibm_fez')
        if b.configuration().simulator is not False or not b.status().operational:raise RuntimeError('Fez unavailable')
        assert_open_plan_submission(service,b)
        prov=snapshot(b,OUT,'benchmark');d['calibration']=prov
        cs=[];pre=[];skipped=[]
        random.Random(3841).shuffle(rows)
        for s,c in rows:
            try:
                c.measure_all()
                c=attach(c,prov)
                candidates=[];t=time.perf_counter()
                for seed in (2075,2076,2077):
                    pm=generate_preset_pass_manager(backend=b,optimization_level=3,seed_transpiler=seed)
                    isa=attach(pm.run(c),prov);two,depth,used=native_stats(isa)
                    candidates.append((two,depth,seed,used,isa))
                two,depth,seed,used,isa=min(candidates,key=lambda x:x[:3])
                stat=dict(s,native_twoq=two,native_depth=depth,seed=seed,physical_qubits=used,transpile_seconds=time.perf_counter()-t)
                try:stat['estimated_duration_seconds']=float(isa.estimate_duration(b.target,unit='s'))
                except Exception:stat['estimated_duration_seconds']=None
                for label,qc in [('logical',c),('native',isa)]:
                    with (OUT/f"{s['name']}_{label}.qpy").open('wb') as f:qpy.dump(qc,f)
                if two>TWO_CAP or depth>DEPTH_CAP:skipped.append(dict(stat,reason='Common native resource cap'));continue
                pre.append(stat);cs.append(isa)
            except Exception as e:skipped.append(dict(s,reason=type(e).__name__+': '+str(e)[:250]))
        d['preflight']=pre;d['skipped']=skipped
        d['circuit_sha256']={p.name:sha256(p) for p in OUT.glob('*.qpy')};save(d)
        if not cs:raise RuntimeError('All circuits blocked by preflight')
        sampler=SamplerV2(mode=b,options={'max_execution_time':CAP,'dynamical_decoupling':{'enable':False},'twirling':{'enable_gates':False,'enable_measure':False}})
        assert assert_open_plan_submission(service,b)['open_plan_verified']
        d['status']='SUBMISSION_ATTEMPT';save(d)
        job=sampler.run(cs,shots=SHOTS);d['job_id']=job.job_id();save(d)
        print(json.dumps(dict(job_id=job.job_id())),flush=True)
        result=job.result(timeout=600);assert len(result)==len(cs)
        out=[]
        for pub,s in zip(result,pre):
            counts=pub.data.meas.get_counts();total=sum(counts.values())
            hits=sum(v for bit,v in counts.items() if math.prod(decode(int(bit,2),s['width']))==s['N'])
            p=hits/total;dur=s['estimated_duration_seconds']
            out.append(dict(s,counts=counts,shots=total,correct_pair_count=hits,unconditional_success=p,
                expected_shots_to_success=1/p if p else None,expected_native_twoq_per_success=s['native_twoq']/p if p else None,
                estimated_duration_per_success_seconds=dur/p if p and dur is not None else None))
        d['results']=out;d['status']='MEASURED_REAL_QPU';save(d);print(json.dumps(d,default=str),flush=True)
        return 0
    except Exception as e:
        d.update(status='STOPPED_NO_RETRY',reason=type(e).__name__+': '+str(e)[:400]);save(d)
        print(json.dumps(d,default=str),flush=True);return 1
if __name__=='__main__':raise SystemExit(main())
