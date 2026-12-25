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

OUT=Path('results/real_qpu/cci_gsc_persistent_boundary')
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

# GSC: overlap on a coherent borrow boundary, consume high-to-low, then
# erase and reuse the local flags. No measurements or solution-dependent data.
def boundary_compute(c,ctrl,target,inverse=False):
    if len(ctrl)==2:c.append(RCCXGate().inverse() if inverse else RCCXGate(),list(ctrl)+[target])
    else:toggle(c,ctrl,target)

def flags_needed(L,block):
    return (L+block-1)//block+min(block,L)-1 if block else 0

def persistent_link(c,incoming,bits,outgoing,scratch,inverse=False):
    # Bits are already complemented. Preserve the incoming borrow and all
    # previous data. The intermediate prefix is local and recycled immediately.
    chain=[];last=incoming
    for i,bit in enumerate(bits[:-1]):
        triple=[last,bit,scratch[i]];c.append(RCCXGate(),triple)
        chain.append(triple);last=scratch[i]
    c.append(RCCXGate().inverse() if inverse else RCCXGate(),[last,bits[-1],outgoing])
    for triple in reversed(chain):c.append(RCCXGate().inverse(),triple)

def window_subtract(c,reg,j,ctrl,aux,block):
    if j>=len(reg):return
    if block==0:
        subtract_power(c,reg,j,ctrl,[]);return
    starts=list(range(j,len(reg),block));B=len(starts)
    flags=aux[:B];scratch=aux[B:B+min(block,len(reg)-j)-1]
    assert len(aux)>=flags_needed(len(reg)-j,block)
    # Complement once: subtraction becomes addition on the bitwise inverse.
    # Borrow flags now use positive controls, avoiding repeated negation.
    c.x(reg[j:])
    boundary_compute(c,ctrl,flags[0])
    # Persist one coherent flag per boundary, computed only from the preceding
    # local window and its already-computed incoming flag, not the entire prefix.
    for k in range(1,B):
        bits=reg[starts[k-1]:starts[k]]
        persistent_link(c,flags[k-1],bits,flags[k],scratch)
    for k in reversed(range(B)):
        start=starts[k];stop=min(len(reg),start+block);local=[flags[k]]+scratch[:stop-start-1]
        for t in range(start+1,stop):
            c.append(RCCXGate(),[local[t-start-1],reg[t-1],local[t-start]])
        for t in reversed(range(start,stop)):
            c.cx(local[t-start],reg[t])
            if t>start:c.append(RCCXGate().inverse(),[local[t-start-1],reg[t-1],local[t-start]])
        # The preceding window remains untouched until its downstream flag
        # is erased. This preserves exact relative phase, not just truth values.
        if k:
            persistent_link(c,flags[k-1],reg[starts[k-1]:starts[k]],flags[k],scratch,True)
        else:boundary_compute(c,ctrl,flags[0],True)
    c.x(reg[j:])

def windows(N,w,K,steps,block):
    assert K>=w and steps<=K-1
    m=w-2;L=K-1;n=m+L;aux=list(range(n,n+flags_needed(L,block))) if block else []
    c=QuantumCircuit(n+len(aux));q=list(range(m,n))
    init_value(c,q,(N-1-(1<<(w-1)))//2)
    for i in range(m):window_subtract(c,q,i,[i],aux,block)
    p=[(i+1,i) for i in range(m)]+[(w-1,None)]
    for k in range(steps):
        for offset,wire in p:
            window_subtract(c,q,k+offset,[q[k]]+([] if wire is None else [wire]),aux,block)
    return c

def make_windows(N,w,mode,block,stop_early):
    m=w-2;n=2*w-3;low=windows(N,w,w,w-1,block)
    if mode=='zero':
        c=QuantumCircuit(low.num_qubits);c.h(range(m));c.compose(low,inplace=True);return c
    theta=math.pi if mode=='one_pi' else math.pi/2
    K=public_modulus_width(N,w)
    u=windows(N,w,K,w-1 if stop_early else K-1,block)
    c=QuantumCircuit(u.num_qubits);c.h(range(m));c.compose(u,inplace=True)
    high=list(range(n,m+K-1))
    if high:phase_zero(c,high,theta)
    else:c.global_phase+=theta
    c.compose(u.inverse(),inplace=True)
    c.h(range(m));phase_zero(c,list(range(m)),theta);c.h(range(m))
    mapping=list(range(n))+list(range(m+K-1,m+K-1+low.num_qubits-n))
    c.compose(low,qubits=mapping,inplace=True)
    return c

def verify_and_build():
    # Check every carry window for arbitrary basis values and exact phase,
    # including arbitrary external enable bits. All ancillas must be clean.
    for width in (2,3,4,5):
        for block in (0,2,3,width):
            for nc in (0,1,2):
                for j in range(width):
                    reg=list(range(width));ctrl=list(range(width,width+nc));aux=list(range(width+nc,width+nc+flags_needed(width,block)))
                    c=QuantumCircuit(width+nc+len(aux));window_subtract(c,reg,j,ctrl,aux,block)
                    for x in range(1<<(width+nc)):
                        v=x&((1<<width)-1);en=x>>width
                        y=(v-((1<<j) if en==(1<<nc)-1 else 0))%(1<<width)
                        validate_exact(sparse(c,x),y+(en<<width))
    rows=[]
    for N,w in [(21,3),(91,4),(143,4),(209,5),(1517,6),(1591,6)]:
        m=w-2;n=2*w-3;K=public_modulus_width(N,w);M=1<<m;labels=[]
        for x in range(M):
            p=(1<<(w-1))+1+2*x;q=N*pow(p,-1,1<<w)%(1<<w)
            labels.append((x+((q>>1)<<m),p*q==N))
        blocks=sorted(set([0,2,3,4,K-1]))
        for block in blocks:
            low=windows(N,w,w,w-1,block)
            for x,(out,ok) in enumerate(labels):validate_exact(sparse(low,x),out)
            specs=[('zero',True)]
            if w<=5:
                # Both a complete quotient suffix and the early residual
                # carry boundary must mark exactly the same candidates.
                for stop in (True,False):
                    u=windows(N,w,K,w-1 if stop else K-1,block)
                    for x,(out,ok) in enumerate(labels):
                        p=(1<<(w-1))+1+2*x;q=1+2*(out>>m)
                        high=((N-p*q)//(1<<w))%(1<<(K-w)) if stop else ((N*pow(p,-1,1<<K)%(1<<K))>>w)
                        y=out+(high<<n);validate_exact(sparse(u,x),y)
                        assert (high==0)==ok,(N,p,q,stop,high)
                    # Full suffix is a control only for fixed pi or pi/2
                    # appropriate to the fixed experiment, not chosen via outcomes.
                    for mode in ('one_pi','one_halfpi'):
                        if not stop and (N!=21 or block not in (2,K-1)):continue
                        specs.append((mode,stop))
            for mode,stop in specs:
                t=time.perf_counter();c=make_windows(N,w,mode,block,stop);gen=time.perf_counter()-t
                v=sparse(c);assert all(x<1<<n for x in v),(N,block,mode,stop)
                theta=0 if mode=='zero' else math.pi if mode=='one_pi' else math.pi/2
                z=cmath.exp(1j*theta);mean=sum(z if ok else 1 for out,ok in labels)/M
                expected={out:((z if ok else 1)+(z-1)*mean)/math.sqrt(M) for out,ok in labels}
                assert all(abs(v.get(x,0)-expected.get(x,0))<1e-8 for x in set(v)|set(expected)),(N,block,mode,stop)
                p=float(sum(abs(v.get(out,0))**2 for out,ok in labels if ok))
                arm='inplace_low' if mode=='zero' else 'early_residual' if stop else 'full_suffix'
                s=dict(name=f'N{N}_{arm}_{mode}_B{block}',N=N,width=w,arm=arm,mode=mode,block_width=block,
                    modulus_width=K,ideal_success=p,data_qubits=n,workspace_qubits=c.num_qubits-n,
                    logical_ops=dict(c.count_ops()),logical_depth=c.depth(),generator_seconds=gen,
                    phase_selection='Fixed pi or pi/2, both reported',
                    boundary='Persistent local boundary flags; exact uncompute and reused scratch' if block else 'Direct multi-control subtraction')
                rows.append((s,c))
    return rows

def topology_layout(b,c,data_n):
    # A candidate embedding, not a substitute for fresh empirical screening.
    # Keep the previously screened five-qubit core when usable, then extend
    # into a connected patch guided by each logical interaction graph.
    from collections import deque
    g={q:set() for q in range(b.num_qubits)}
    for a,z in b.coupling_map.get_edges():g[a].add(z);g[z].add(a)
    props=b.properties()
    quality={}
    for q in g:
        try:
            if not props.is_qubit_operational(q):continue
            x=float(props.readout_error(q))+3e-6/float(props.t2(q))
            if math.isfinite(x):quality[q]=x
        except Exception:pass
    root=[16,3,23,2,4][:min(data_n,5)]
    if not root or any(q not in quality for q in root):return None
    n=c.num_qubits;mapping={i:q for i,q in enumerate(root)}
    weights=[[0.]*n for _ in range(n)]
    from itertools import combinations
    for inst in c.data:
        ix=[c.find_bit(q).index for q in inst.qubits]
        if len(ix)>1:
            for a,z in combinations(ix,2):weights[a][z]+=1/len(ix);weights[z][a]+=1/len(ix)
    def distances(q):
        d={q:0};todo=deque([q])
        while todo:
            a=todo.popleft()
            for z in g[a]:
                if z in quality and z not in d:d[z]=d[a]+1;todo.append(z)
        return d
    cache={q:distances(q) for q in quality}
    while len(mapping)<n:
        used=set(mapping.values());front=set().union(*(g[q] for q in used))-used
        front=[q for q in front if q in quality]
        if not front:return None
        i=max((i for i in range(n) if i not in mapping),key=lambda i:(sum(weights[i][j] for j in mapping),sum(weights[i]),-i))
        q=min(front,key=lambda q:(sum(weights[i][j]*cache[q].get(z,1000) for j,z in mapping.items())+quality[q],q))
        mapping[i]=q
    return [mapping[i] for i in range(n)]

def main():
    d=dict(experiment='CCI_GSC_persistent_boundary',research_lead='Chase Lunsford / CaMaLabs',
        utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
        status='PREFLIGHT_PENDING',paid_runtime_authorized=False,simulator_fallback=False,no_postselection=True,
        max_jobs=1,max_execution_time_seconds_per_job=CAP,shots_per_circuit=SHOTS,native_twoq_cap=TWO_CAP,
        comparison='Persistent coherent GSC boundary borrow flags with local relative-phase prefix compute/uncompute, recycled scratch and early residual-zero constraint. Direct/full-width controls; fixed phases, no factor-dependent circuit generation.')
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
                layouts=[('automatic',None)]
                audit=[]
                if s['N'] in (21,91,143) or s['mode']=='zero':
                    try:
                        hinted=topology_layout(b,c,s['data_qubits'])
                        if hinted is not None:layouts.append(('screened_core_extension',hinted))
                    except Exception as e:audit.append(dict(policy='screened_core_extension',error=type(e).__name__+': '+str(e)[:200]))
                for label,layout in layouts:
                    try:
                        pm=generate_preset_pass_manager(backend=b,optimization_level=3,seed_transpiler=2075,initial_layout=layout)
                        isa=attach(pm.run(c),prov);two,depth,used=native_stats(isa)
                        candidates.append((two,depth,2075,used,isa,label))
                        audit.append(dict(policy=label,initial_layout=layout,two=two,depth=depth,physical_qubits=used))
                    except Exception as e:audit.append(dict(policy=label,error=str(e)[:200]))
                if not candidates:raise RuntimeError('All layout candidates failed')
                # Same resource criterion for all candidates; no factor outcomes
                # enter the selection. Record automatic and hinted placement.
                two,depth,seed,used,isa,label=min(candidates,key=lambda x:x[:3])
                s=dict(s,layout_policy=label,layout_search=audit)
                stat=dict(s,native_twoq=two,native_depth=depth,seed=seed,physical_qubits=used,transpile_seconds=time.perf_counter()-t)
                try:stat['estimated_duration_seconds']=float(isa.estimate_duration(b.target,unit='s'))
                except Exception:stat['estimated_duration_seconds']=None
                for label,qc in [('logical',c),('native',isa)]:
                    with (OUT/f"{s['name']}_{label}.qpy").open('wb') as f:qpy.dump(qc,f)
                if two>TWO_CAP or depth>DEPTH_CAP:skipped.append(dict(stat,reason='Common native resource cap'));continue
                pre.append(stat);cs.append(isa)
            except Exception as e:skipped.append(dict(s,reason=type(e).__name__+': '+str(e)[:250]))
        d['feasible_candidates']=pre;d['skipped']=skipped
        best={}
        for i,s in enumerate(pre):
            key=(s['N'],s['arm'],s['mode'])
            if key not in best or (s['native_twoq'],s['native_depth'])<(pre[best[key]]['native_twoq'],pre[best[key]]['native_depth']):best[key]=i
        indices=list(best.values());pre=[pre[i] for i in indices];cs=[cs[i] for i in indices]
        d['preflight']=pre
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
