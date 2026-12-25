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

OUT=Path('results/real_qpu/cci_structural_ripple_carry')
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

def init_value(c,reg,v):
    for i,q in enumerate(reg):
        if (v>>i)&1:c.x(q)

def phase_zero(c,ix,theta):
    c.x(ix)
    if len(ix)==1:c.p(theta,ix[0])
    elif len(ix)==2:c.cp(theta,*ix)
    else:c.mcp(theta,ix[:-1],ix[-1])
    c.x(ix)

# Explicit Cuccaro-style ripple network. Relative-phase carry gates
# are paired with their exact inverses. No factor truth table in generation.
from qiskit.circuit.library import RCCXGate
from qiskit.quantum_info import Operator
from collections import defaultdict
import cmath
from functools import lru_cache

def workspace(w):
    n=2*w-3;L=2*w-1
    return n,list(range(n,n+L)),list(range(n+L,n+2*L)),n+2*L

def circuit(w):
    n,r,a,h=workspace(w)
    return QuantumCircuit(h+1)

def carry(c,a,b,h,relative,reverse=False):
    if not reverse:
        c.cx(a,b);c.cx(a,h)
        if relative:c.append(RCCXGate(),[h,b,a])
        else:c.ccx(h,b,a)
    else:
        if relative:c.append(RCCXGate().inverse(),[h,b,a])
        else:c.ccx(h,b,a)
        c.cx(a,h);c.cx(h,b)

def ripple(c,a,b,h,relative):
    # Fixed-width addition, carry-out discarded; carry-in h restored.
    for j in range(len(b)-1):carry(c,a[j],b[j],h if j==0 else a[j-1],relative)
    j=len(b)-1
    c.cx(a[j],b[j]);c.cx(h if j==0 else a[j-1],b[j])
    for j in reversed(range(len(b)-1)):carry(c,a[j],b[j],h if j==0 else a[j-1],relative,True)

def row_add(c,reg,add,h,terms,ctrl,sign,relative):
    if not reg:return
    load=c.copy_empty_like()
    for offset,q in terms:
        if offset<len(reg):toggle(load,list(ctrl)+([] if q is None else [q]),add[offset])
    c.compose(load,inplace=True)
    r=c.copy_empty_like();ripple(r,add[:len(reg)],reg,h,relative)
    c.compose(r if sign==1 else r.inverse(),inplace=True)
    c.compose(load.inverse(),inplace=True)

def qr_construct(N,w,relative):
    m=w-2;n,r,a,h=workspace(w);r=r[:w-1];c=circuit(w)
    init_value(c,r,(N-1-(1<<(w-1)))//2)
    row_add(c,r,a,h,[(i,i) for i in range(m)],[],-1,relative)
    p=[(0,None),(w-1,None)]+[(i+1,i) for i in range(m)]
    for k in range(1,w):
        q=m+k-1;c.cx(r[k-1],q);row_add(c,r[k-1:],a,h,p,[q],-1,relative)
    return c

def residual_compute(N,w,relative):
    m=w-2;n,r,a,h=workspace(w);c=circuit(w)
    init_value(c,r,(1-N)//2)
    p=[(0,None),(w-1,None)]+[(i+1,i) for i in range(m)]
    row_add(c,r,a,h,[(i-1,q) for i,q in p if i],[],1,relative)
    for j in range(1,w):row_add(c,r[j-1:],a,h,p,[m+j-1],1,relative)
    return c

def structural_marker(N,w,theta,relative,high_only=False):
    n,r,a,h=workspace(w);c=residual_compute(N,w,relative);u=c.copy()
    phase_zero(c,r[w-1:] if high_only else r,theta)
    c.compose(u.inverse(),inplace=True);return c

def build(N,w,arm,mode,relative):
    n,r,a,h=workspace(w);m=w-2;A=circuit(w)
    if arm=='grover':A.h(range(n))
    else:A.h(range(m));A.compose(qr_construct(N,w,relative),inplace=True)
    c=A.copy()
    if mode!='zero':
        theta=math.pi if mode=='one_pi' else math.pi/2
        c.compose(structural_marker(N,w,theta,relative,arm=='cci_high'),inplace=True)
        c.compose(A.inverse(),inplace=True)
        phase_zero(c,list(range(n if arm=='grover' else m)),theta)
        c.compose(A,inplace=True)
    return c

@lru_cache(None)
def rccx_table(name):
    g=RCCXGate() if name=='rccx' else RCCXGate().inverse()
    u=Operator(g).data
    return [(int(abs(u[:,i]).argmax()),complex(u[int(abs(u[:,i]).argmax()),i])) for i in range(8)]

def sparse(c,initial=0):
    # Exact sparse evolution for reversible gates, diagonal phase and H.
    # Never used to construct or specialize the circuits.
    state={initial:cmath.exp(1j*float(c.global_phase))}
    for inst in c.data:
        name=inst.operation.name;ix=[c.find_bit(q).index for q in inst.qubits];mask=sum(1<<i for i in ix)
        nxt=defaultdict(complex)
        for x,amp in state.items():
            if name=='h':
                bit=1<<ix[0];a=amp/math.sqrt(2)
                nxt[x&~bit]+=a;nxt[x|bit]+=(-a if x&bit else a)
            elif name in ('x','cx','ccx','mcx'):
                target=1<<ix[-1];ctrl=mask^target
                nxt[x^target if x&ctrl==ctrl else x]+=amp
            elif name in ('rccx','rccx_dg'):
                v=sum(((x>>q)&1)<<i for i,q in enumerate(ix));u,phase=rccx_table(name)[v]
                y=(x&~mask)|sum(((u>>i)&1)<<q for i,q in enumerate(ix))
                nxt[y]+=amp*phase
            elif name in ('p','cp','mcphase','mcp'):
                nxt[x]+=amp*(cmath.exp(1j*float(inst.operation.params[0])) if x&mask==mask else 1)
            else:raise ValueError('Unsupported verification gate '+name)
        state={x:v for x,v in nxt.items() if abs(v)>1e-12}
    return state

def validate_exact(s,x,wanted=1):
    assert abs(s.get(x,0)-wanted)<1e-8 and sum(abs(v)**2 for i,v in s.items() if i!=x)<1e-8,(x,s,wanted)

def verify_and_build():
    rows=[]
    # Verify the paired ripple adder for every possible input on small widths,
    # including arbitrary carry-in and exact phase; cross-check dense Qiskit.
    for relative in (False,True):
        for k in (1,2,3):
            c=QuantumCircuit(2*k+1);ripple(c,list(range(k)),list(range(k,2*k)),2*k,relative)
            for x in range(1<<(2*k+1)):
                a=x&((1<<k)-1);b=(x>>k)&((1<<k)-1);h=x>>(2*k)
                y=a|(((a+b+h)%(1<<k))<<k)|(h<<(2*k))
                validate_exact(sparse(c,x),y)
                assert abs(Statevector.from_int(x,1<<(2*k+1)).evolve(c).data[y]-1)<1e-8
    for N,w in CASES:
        n,r,a,h=workspace(w);m=w-2
        for relative in (False,True):
            qr=qr_construct(N,w,relative);res=residual_compute(N,w,relative)
            marker=structural_marker(N,w,.713,relative);hi=structural_marker(N,w,.713,relative,True)
            for x in range(1<<m):
                p=(1<<(w-1))+1+2*x;target=(N*pow(p,-1,1<<w)%(1<<w))>>1
                validate_exact(sparse(qr,x),x+(target<<m))
            for x in range(1<<n):
                p,q=decode(x,w);residual=((p*q-N)//2)%(1<<(2*w-1))
                validate_exact(sparse(res,x),x+(residual<<n))
                want=cmath.exp(.713j) if p*q==N else 1
                validate_exact(sparse(marker,x),x,want)
                if p*q%(1<<w)==N%(1<<w):validate_exact(sparse(hi,x),x,want)
            for arm in ('grover','cci_full','cci_high'):
                for mode in ('zero','one_pi','one_halfpi'):
                    if mode=='zero' and (arm=='cci_high' or (arm=='grover' and relative)):continue
                    t=time.perf_counter();c=build(N,w,arm,mode,relative);elapsed=time.perf_counter()-t
                    v=sparse(c);assert all(x<1<<n for x in v),(N,arm,mode)
                    p=float(sum(abs(amp)**2 for x,amp in v.items() if math.prod(decode(x,w))==N))
                    # Recheck against original structural circuit for identical phase schedule.
                    from qrr_cci_structural_arithmetic_no_truth_table import build as old_build
                    ref=sparse_reference(old_build(N,w,arm,mode),n)
                    assert all(abs(v.get(x,0)-ref.get(x,0))<1e-8 for x in set(v)|set(ref)),(N,arm,mode,p)
                    s=dict(name=f'N{N}_{arm}_{mode}_{"relative" if relative else "exact"}',N=N,width=w,arm=arm,mode=mode,
                        carry='relative_phase_paired' if relative else 'exact_Toffoli',ideal_success=p,data_qubits=n,
                        workspace_qubits=c.num_qubits-n,logical_ops=dict(c.count_ops()),logical_depth=c.depth(),
                        generator_seconds=elapsed,phase_selection='Fixed pi or pi/2, both reported',
                        oracle_definition='Reversible shifted partial rows with ripple carry; residual zero phase; clean uncompute')
                    rows.append((s,c))
    return rows

def sparse_reference(c,n):
    # Reference uses the prior direct increment circuit and the same exact simulator.
    v=sparse(c)
    assert all(x<1<<n for x in v)
    # caller provides N through closure? Return distribution instead.
    return v

def main():
    d=dict(experiment='CCI_structural_ripple_carry',research_lead='Chase Lunsford / CaMaLabs',
        utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
        status='PREFLIGHT_PENDING',paid_runtime_authorized=False,simulator_fallback=False,no_postselection=True,
        max_jobs=1,max_execution_time_seconds_per_job=CAP,shots_per_circuit=SHOTS,native_twoq_cap=TWO_CAP,
        comparison='Public-input reversible ripple partial rows with paired exact or relative-phase carry gates. No ANF, truth-table specialization or known marked fractions in generator. Exact sparse validation against original direct increment circuit. Common cap.')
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
                for seed in (2075,):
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
