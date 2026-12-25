"""Public-input reversible arithmetic CCI versus Grover; no answer-derived phase or truth-table synthesis."""
import os,json,math,random,time
from pathlib import Path
from datetime import datetime,timezone
from qiskit import QuantumCircuit,qpy
from qiskit.quantum_info import Statevector
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission
from qrr_hardware_provenance import snapshot,attach,sha256
from qrr_cci_topology_carry_reuse import decode,native_stats

OUT=Path('results/real_qpu/cci_structural_arithmetic_no_truth_table')
CASES=[(21,3),(91,4),(143,4)]
SHOTS=256;CAP=30;TWO_CAP=120;DEPTH_CAP=340

def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')
# No solution enumeration or truth-table synthesis in any circuit generator.
# The product residual is (p*q-N)/2; p,q are odd, so bit zero is redundant.
def toggle(c,ctrl,t):
    if not ctrl:c.x(t)
    elif len(ctrl)==1:c.cx(ctrl[0],t)
    elif len(ctrl)==2:c.ccx(*ctrl,t)
    else:c.mcx(ctrl,t)

def add_power(c,reg,j,ctrl,sign):
    if j>=len(reg):return
    order=range(len(reg)-1,j-1,-1) if sign==1 else range(j,len(reg))
    for k in order:toggle(c,list(ctrl)+reg[j:k],reg[k])

def init_value(c,reg,v):
    for i,q in enumerate(reg):
        if (v>>i)&1:c.x(q)

def qr_construct(N,w):
    m=w-2;n=2*w-3;reg=list(range(n,n+w-1))
    c=QuantumCircuit(n+2*w-1)
    init_value(c,reg,(N-1-(1<<(w-1)))//2)
    for i in range(m):add_power(c,reg,i,[i],-1)
    # Derive q bits by subtracting shifted p until the residual is zero.
    # Only public N and register widths appear in gate generation.
    p=[(0,None),(w-1,None)]+[(i+1,i) for i in range(m)]
    for k in range(1,w):
        q=m+k-1;c.cx(reg[k-1],q)
        for i,wire in p:
            add_power(c,reg,k-1+i,[q]+([] if wire is None else [wire]),-1)
    return c

def residual_compute(N,w):
    m=w-2;n=2*w-3;reg=list(range(n,n+2*w-1))
    c=QuantumCircuit(n+2*w-1)
    init_value(c,reg,(1-N)//2)
    p=[(0,None),(w-1,None)]+[(i+1,i) for i in range(m)]
    q=[(0,None)]+[(j,m+j-1) for j in range(1,w)]
    for i,a in p:
        for j,b in q:
            if i+j==0:continue
            add_power(c,reg,i+j-1,[x for x in (a,b) if x is not None],1)
    return c

def phase_zero(c,ix,theta):
    c.x(ix)
    if len(ix)==1:c.p(theta,ix[0])
    elif len(ix)==2:c.cp(theta,*ix)
    else:c.mcp(theta,ix[:-1],ix[-1])
    c.x(ix)

def structural_marker(N,w,theta,high_only=False):
    n=2*w-3;c=residual_compute(N,w);u=c.copy()
    # High-only equality is valid on the CCI modularly conditioned subspace.
    phase_zero(c,list(range(n+(w-1 if high_only else 0),n+2*w-1)),theta)
    c.compose(u.inverse(),inplace=True)
    return c

def build(N,w,arm,mode):
    n=2*w-3;m=w-2;A=QuantumCircuit(n+2*w-1)
    if arm=='grover':A.h(range(n))
    else:
        A.h(range(m));A.compose(qr_construct(N,w),inplace=True)
    c=A.copy()
    if mode!='zero':
        theta=math.pi if mode=='one_pi' else math.pi/2
        c.compose(structural_marker(N,w,theta,arm=='cci_high'),inplace=True)
        c.compose(A.inverse(),inplace=True)
        phase_zero(c,list(range(n if arm=='grover' else m)),theta)
        c.compose(A,inplace=True)
    return c

def success(prob,N,w):
    return float(sum(v for i,v in enumerate(prob) if math.prod(decode(i,w))==N))

def verify_and_build():
    rows=[]
    for N,w in CASES:
        n=2*w-3;m=w-2;total=n+2*w-1;dim=1<<total
        qr=qr_construct(N,w);res=residual_compute(N,w)
        mark=structural_marker(N,w,.713);hi=structural_marker(N,w,.713,True)
        for x in range(1<<m):
            a=(1<<(w-1))+1+2*x
            target=(N*pow(a,-1,1<<w)%(1<<w))>>1
            expected=x+(target<<m)
            v=Statevector.from_int(x,dim).evolve(qr)
            assert abs(v.data[expected]-1)<1e-8,(N,x,expected)
        # Exhaustive checks are validation only, never inputs to circuit construction.
        for x in range(1<<n):
            a,b=decode(x,w);r=((a*b-N)//2)%(1<<(2*w-1))
            v=Statevector.from_int(x,dim).evolve(res)
            assert abs(v.data[x+(r<<n)]-1)<1e-8,(N,x,r)
            wanted=complex(math.cos(.713),math.sin(.713)) if a*b==N else 1
            assert abs(Statevector.from_int(x,dim).evolve(mark).data[x]-wanted)<1e-8
            if a*b%(1<<w)==N%(1<<w):assert abs(Statevector.from_int(x,dim).evolve(hi).data[x]-wanted)<1e-8
        for arm in ('grover','cci_full','cci_high'):
            for mode in ('zero','one_pi','one_halfpi'):
                if mode=='zero' and arm=='cci_high':continue
                t=time.perf_counter();c=build(N,w,arm,mode);gen=time.perf_counter()-t
                v=Statevector.from_instruction(c).probabilities()
                assert sum(v[1<<n:])<1e-8,(N,arm,mode)
                p=success(v[:1<<n],N,w)
                s=dict(name=f'N{N}_{arm}_{mode}',N=N,width=w,arm=arm,mode=mode,ideal_success=p,
                    data_qubits=n,workspace_qubits=2*w-1,logical_ops=dict(c.count_ops()),logical_depth=c.depth(),
                    generator_seconds=gen,phase_selection='Fixed independently of factor count; pi or pi/2, both reported',
                    oracle_definition='Reversible shifted additions of p_i*q_j, subtract N, zero phase, exact uncompute',
                    stateprep_definition='Uniform factors' if arm=='grover' else 'Reversible digit-by-digit modular quotient, residual cleared')
                rows.append((s,c))
    return rows

def main():
    d=dict(experiment='CCI_structural_arithmetic_no_truth_table',research_lead='Chase Lunsford / CaMaLabs',
        utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
        status='PREFLIGHT_PENDING',paid_runtime_authorized=False,simulator_fallback=False,no_postselection=True,
        max_jobs=1,max_execution_time_seconds_per_job=CAP,shots_per_circuit=SHOTS,native_twoq_cap=TWO_CAP,
        comparison='Uniform public-N reversible quotient and multiplication residual circuits; no ANF, truth tables, marked-count phase choice or solution labels in generator; both fixed phases reported. Validation enumerates small domains independently. Common cap.')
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
                from qiskit import ClassicalRegister
                cr=ClassicalRegister(s['data_qubits'],'meas');c.add_register(cr)
                c.measure(range(s['data_qubits']),cr);c=attach(c,prov)
                candidates=[];t=time.perf_counter()
                for seed in (2075,2076):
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
        if not cs:
            d['status']='PREFLIGHT_ONLY_NO_FEASIBLE_HARDWARE';save(d);print(json.dumps(d,default=str),flush=True);return 0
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
