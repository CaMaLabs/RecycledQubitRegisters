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

OUT=Path('results/real_qpu/cci_inplace_quotient_extension')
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

def phase_zero(c,ix,theta):
    c.x(ix)
    if len(ix)==1:c.p(theta,ix[0])
    elif len(ix)==2:c.cp(theta,*ix)
    else:c.mcp(theta,ix[:-1],ix[-1])
    c.x(ix)

# Direct reversible in-place quotient construction.
# Each successive residual bit becomes an output quotient bit, rather than
# being copied into a second register and then erased.
from qiskit.circuit.library import RCCXGate
from qrr_cci_structural_ripple_carry import sparse,validate_exact,structural_marker as ripple_marker,workspace
import cmath

def quotient_toggle(c,ctrl,target,aux):
    if len(ctrl)<3 or not aux:
        toggle(c,ctrl,target);return
    assert len(aux)>=len(ctrl)-2
    chain=[[ctrl[0],ctrl[1],aux[0]]]
    c.append(RCCXGate(),chain[0])
    for j,bit in enumerate(ctrl[2:-1],1):
        triple=[aux[j-1],bit,aux[j]];c.append(RCCXGate(),triple);chain.append(triple)
    c.ccx(aux[len(chain)-1],ctrl[-1],target)
    for triple in reversed(chain):c.append(RCCXGate().inverse(),triple)

def subtract_power(c,reg,j,ctrl,aux):
    # Low-to-high controlled subtraction: all higher borrows induced by
    # low bits already toggled; exact inverse of high-to-low increment.
    for k in range(j,len(reg)):
        quotient_toggle(c,list(ctrl)+reg[j:k],reg[k],aux)

def in_place_quotient(N,w,K,relative=False):
    assert K>=w
    m=w-2;L=K-1;n=m+L
    aux=list(range(n,n+max(0,K-3))) if relative else []
    c=QuantumCircuit(n+len(aux));q=list(range(m,n))
    init_value(c,q,(N-1-(1<<(w-1)))//2)
    # Remove candidate low p bits from the public initial residual.
    for i in range(m):subtract_power(c,q,i,[i],aux)
    p=[(i+1,i) for i in range(m)]+[(w-1,None)]
    for k in range(L):
        # q[k] already equals the next quotient digit. The p0=1 term
        # would clear it without borrow; KEEP it and update only the suffix.
        for offset,wire in p:
            subtract_power(c,q,k+offset,[q[k]]+([] if wire is None else [wire]),aux)
    return c

def public_modulus_width(N,w):
    # p and q domains fixed publicly. If p*q≡N mod 2^K and the maximum
    # possible absolute difference is smaller than 2^K, equality is exact.
    pmin=(1<<(w-1))+1;pmax=(1<<w)-1;qmax=(1<<w)-1
    bound=max(abs(pmin-N),abs(pmax*qmax-N))
    return max(w,bound.bit_length())

def make(N,w,arm,mode,relative=False):
    m=w-2;n=2*w-3;low=in_place_quotient(N,w,w,False)
    if mode=='zero':
        c=QuantumCircuit(n);c.h(range(m));c.compose(low,inplace=True);return c
    theta=math.pi if mode=='one_pi' else math.pi/2
    if arm=='hybrid_ripple':
        _,r,a,h=workspace(w)
        A=QuantumCircuit(h+1);A.h(range(m));A.compose(low,qubits=range(n),inplace=True)
        c=A.copy()
        c.compose(ripple_marker(N,w,theta,True,True),inplace=True)
        c.compose(A.inverse(),inplace=True);phase_zero(c,list(range(m)),theta);c.compose(A,inplace=True)
        return c
    K=public_modulus_width(N,w)
    u=in_place_quotient(N,w,K,relative)
    c=QuantumCircuit(u.num_qubits);c.h(range(m))
    c.compose(u,inplace=True)
    high=list(range(n,m+K-1))
    if high:phase_zero(c,high,theta)
    else:c.global_phase+=theta
    c.compose(u.inverse(),inplace=True)
    c.h(range(m));phase_zero(c,list(range(m)),theta);c.h(range(m))
    # At output only reconstruct the low factor, not the now-unneeded
    # verification suffix. All workspace is clean and no postselection.
    c.compose(low,qubits=range(n),inplace=True)
    return c

def verify_and_build():
    rows=[]
    for N,w in [(21,3),(91,4),(143,4),(209,5),(1517,6),(1591,6)]:
        m=w-2;n=2*w-3;K=public_modulus_width(N,w);M=1<<m
        low=in_place_quotient(N,w,w,False);labels=[]
        for x in range(M):
            p=(1<<(w-1))+1+2*x
            q=N*pow(p,-1,1<<w)%(1<<w)
            out=x+((q>>1)<<m);validate_exact(sparse(low,x),out)
            labels.append((out,p*q==N))
        # Only small and intermediate cases amplify; wider cases test
        # structural preparation scaling independently under the same cap.
        specs=[('inplace_low','zero',False)]
        if w<=5:
            for rel in (False,True):
                u=in_place_quotient(N,w,K,rel)
                for x in range(M):
                    p=(1<<(w-1))+1+2*x
                    q=N*pow(p,-1,1<<K)%(1<<K)
                    validate_exact(sparse(u,x),x+((q>>1)<<m))
                    assert (q<(1<<w))==labels[x][1],(N,p,q)
                for mode in ('one_pi','one_halfpi'):specs.append(('quotient_extension',mode,rel))
        if w<=4:
            for mode in ('one_pi','one_halfpi'):specs.append(('hybrid_ripple',mode,True))
        for arm,mode,rel in specs:
            t=time.perf_counter();c=make(N,w,arm,mode,rel);gen=time.perf_counter()-t
            v=sparse(c)
            assert all(x<1<<n for x in v),(N,arm,mode)
            theta=0 if mode=='zero' else math.pi if mode=='one_pi' else math.pi/2
            z=cmath.exp(1j*theta);mean=sum(z if ok else 1 for out,ok in labels)/M
            expected={out:((z if ok else 1)+(z-1)*mean)/math.sqrt(M) for out,ok in labels}
            assert all(abs(v.get(x,0)-expected.get(x,0))<1e-8 for x in set(v)|set(expected)),(N,arm,mode,v,expected)
            p=float(sum(abs(v.get(out,0))**2 for out,ok in labels if ok))
            s=dict(name=f'N{N}_{arm}_{mode}_{"relative" if rel else "exact"}',N=N,width=w,arm=arm,mode=mode,
                  modulus_width=K,carry='relative_phase_paired' if rel else 'exact',ideal_success=p,
                  data_qubits=n,workspace_qubits=c.num_qubits-n,logical_ops=dict(c.count_ops()),logical_depth=c.depth(),
                  generator_seconds=gen,phase_selection='Fixed pi or pi/2, both reported',
                  oracle_definition='Reversible modular quotient extension and zero suffix' if arm=='quotient_extension' else 'High product residual via ripple' if arm=='hybrid_ripple' else 'None; public-input in-place quotient')
            rows.append((s,c))
    return rows

def main():
    d=dict(experiment='CCI_inplace_quotient_extension',research_lead='Chase Lunsford / CaMaLabs',
        utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
        status='PREFLIGHT_PENDING',paid_runtime_authorized=False,simulator_fallback=False,no_postselection=True,
        max_jobs=1,max_execution_time_seconds_per_job=CAP,shots_per_circuit=SHOTS,native_twoq_cap=TWO_CAP,
        comparison='Public-input in-place modular quotient; hybrid ripple and extended modular quotient zero-suffix phase oracle; fixed phase settings, no ANF/truth-table or factor-dependent generation. Exact sparse verification; wider preparation-only controls. Common cap.')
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
                for seed,layout in [(2075,None),(2076,None)]+([(2075,[16,3,23,2,4][:c.num_qubits])] if c.num_qubits<=5 else []):
                    pm=generate_preset_pass_manager(backend=b,optimization_level=3,seed_transpiler=seed,initial_layout=layout)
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
