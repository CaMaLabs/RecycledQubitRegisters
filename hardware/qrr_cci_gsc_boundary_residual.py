"""GSC exact boundary-residual cancellation and fused parity phase synthesis.
No candidate enumeration, solution-specific phase angles, or postselection.
"""
import math,time,random,cmath,json,os
from pathlib import Path
from collections import Counter,defaultdict
from functools import lru_cache
from qiskit import QuantumCircuit
from qiskit.circuit.library import RCCXGate
import qrr_cci_gsc_cabr_recycled as rec
import qrr_cci_gsc_cabr_stitched as prior
from qrr_cci_gsc_clean_state_fold import compact,sparse,phase_zero,public_modulus_width,toggle
base=rec.base
OUT=Path('results/real_qpu/cci_gsc_boundary_residual')
CASES=rec.CASES
TARGETS=rec.TARGETS

def residual_coeff(N,w,K,t,block):
    # Low columns satisfy pq == N (mod 2**w). Their unnormalized
    # integer sum equals N_low + 2**w * outgoing carry.
    # Accumulate only that carry and remaining high-column products.
    assert K>=w
    g,q,seams=prior.quotient_graph(N,w,block);m=w-2
    p=[1]+list(range(2,m+2))+[1];M=1<<(K-w);C=Counter()
    carry=seams[-1]['outgoing']
    for i,a in enumerate(carry):
        if a:C[() if a==1 else (a,)]+=1<<i
    for i,a in enumerate(p):
        for j,b in enumerate(q):
            if i+j>=w and a and b:C[tuple(sorted(set((a,b))-{1}))]+=1<<(i+j-w)
    C[()]-=N>>w
    return g,q,seams,{k:(t*v)%M for k,v in C.items() if (t*v)%M}

@lru_cache(None)
def residual_poly(N,w,K,t,flip):
    g,q,seams,coeff=residual_coeff(N,w,K,t,2);m=w-2;M=1<<(K-w)
    assert m<=rec.MAX_LOCAL
    roots={a for akey in coeff for a in akey}
    # Bounded symbolic Boolean algebra on public-input carry nodes.
    v={0:frozenset(),1:frozenset((0,))}
    for i in range(m):v[i+2]=frozenset((0,1<<i)) if (flip>>i)&1 else frozenset((1<<i,))
    for k in g.reachable(roots):
        op,args=g.nodes[k];s=set()
        if op=='xor':
            for a in args:s.symmetric_difference_update(v[a])
        else:
            for a in v[args[0]]:
                for b in v[args[1]]:s.symmetric_difference_update((a|b,))
        v[k]=frozenset(s)
    def add(a,b):
        c=a.copy()
        for k,z in b.items():c[k]=(c.get(k,0)+z)%M
        return {k:z for k,z in c.items() if z}
    def mul(a,b):
        c={}
        for i,x in a.items():
            for j,y in b.items():c[i|j]=(c.get(i|j,0)+x*y)%M
        return {k:z for k,z in c.items() if z}
    def integer(poly):
        a={}
        for k in sorted(poly):
            b={k:1};a=add(add(a,b),{i:-2*z for i,z in mul(a,b).items()})
        return a
    memo={a:integer(v[a]) for a in roots};R={}
    for key,z in coeff.items():
        value={0:z}
        for a in key:value=mul(value,memo[a])
        R=add(R,value)
    return R

def parity_coefficients(poly,M):
    # AND(x_1,...,x_k) = sum_nonempty (-1)**(|S|-1) XOR(S)/2**(k-1).
    # Combine integer numerators exactly modulo common denominator.
    degree=max([1]+[a.bit_count() for a in poly]);scale=1<<(degree-1)
    denom=M*scale;acc=Counter()
    for a,v in poly.items():
        if not a:acc[0]+=v*scale;continue
        unit=v*(scale>>(a.bit_count()-1));s=a
        while s:
            acc[s]+=unit*(1 if s.bit_count()%2 else -1)
            s=(s-1)&a
    return {a:v%denom for a,v in acc.items() if v%denom},denom

def parity_circuit(poly,M,n,order=None):
    # Partition parities by a pivot; walk the parity states in Gray-code
    # or nearest-Hamming order without resetting after every term.
    coeff,D=parity_coefficients(poly,M);order=list(range(n)) if order is None else order
    c=QuantumCircuit(n);c.global_phase=math.tau*coeff.get(0,0)/D
    groups=defaultdict(dict)
    for a,v in sorted(coeff.items()):
        if not a:continue
        pivot=next(i for i in reversed(order) if (a>>i)&1)
        groups[pivot][a^(1<<pivot)]=v
    for pivot,values in sorted(groups.items()):
        keys=set(values);other=[i for i in order if i!=pivot]
        # Sparse nearest-neighbor and compressed reflected Gray traversal.
        greedy=[];state=0;todo=set(keys)
        while todo:
            x=min(todo,key=lambda a:((a^state).bit_count(),a))
            greedy.append(x);todo.remove(x);state=x
        involved=[i for i in other if any((k>>i)&1 for k in keys)]
        gray=[]
        for k in range(1<<len(involved)):
            g=k^(k>>1);a=sum(1<<i for j,i in enumerate(involved) if (g>>j)&1)
            if a in keys:gray.append(a)
        def cost(path):
            v=0;total=0
            for x in path:total+=(x^v).bit_count();v=x
            return total+v.bit_count()
        path=min((greedy,gray,list(reversed(gray))),key=cost);state=0
        for x in path:
            for i in rec.wires(x^state,n):c.cx(i,pivot)
            c.p(math.tau*values[x]/D,pivot);state=x
        for i in rec.wires(state,n):c.cx(i,pivot)
    return c

def best_parity(poly,M,n,m):
    # Fixed permutations, with quotient targets chosen as pivots first.
    orders=[list(range(m))+list(range(m,n)),list(reversed(range(m)))+list(range(m,n))]
    if n==m:orders += [list(range(i,m))+list(range(i)) for i in range(1,m)]
    circuits=[parity_circuit(poly,M,n,o) for o in orders]
    return min(circuits,key=lambda c:(c.count_ops().get('cx',0),c.depth(),len(c.data)))

@lru_cache(None)
def parity_phase(N,w,K,t):
    m=w-2;M=1<<(K-w);rank=[]
    # Coefficients depend on the public arithmetic, not which inputs factor N.
    for flip in rec.polarities(m):
        poly=residual_poly(N,w,K,t,flip)
        # Certified equality against the previous direct integer polynomial.
        assert {a:v<<w for a,v in poly.items()}==rec.integer_phase_poly(N,w,K,t,flip),(N,w,K,t,flip)
        c=best_parity(poly,M,m,m)
        out=QuantumCircuit(m)
        if flip:out.x(rec.wires(flip,m))
        out.compose(c,inplace=True)
        if flip:out.x(rec.wires(flip,m))
        rank.append((out.count_ops().get('cx',0),out.depth(),len(out.data),flip,out))
    return min(rank,key=lambda a:a[:4])[-1]

@lru_cache(None)
def parity_material(N,w):
    m=w-2;n=2*w-3;rank=[]
    for flip in rec.polarities(m):
        for tree_on in (False,True):
            deltas,tree=rec.xor_tree(rec.bounded_anf(N,w,flip)[1:],tree_on)
            # Conjugating all target X gates by H yields a single diagonal
            # polynomial. Distinct quotient targets share input-only parities.
            poly={}
            for j,d in enumerate(deltas):
                for a in d:
                    k=a|(1<<(m+j));poly[k]=poly.get(k,0)^1
            poly={k:v for k,v in poly.items() if v}
            active=[m+j for j,d in enumerate(deltas) if d]
            c=QuantumCircuit(n)
            if flip:c.x(rec.wires(flip,m))
            if active:c.h(active)
            c.compose(best_parity(poly,2,n,m),inplace=True)
            if active:c.h(active)
            if flip:c.x(rec.wires(flip,m))
            for p,j in tree:c.cx(m+p,m+j)
            rank.append((c.count_ops().get('cx',0),c.depth(),len(c.data),flip,tree_on,c))
    return min(rank,key=lambda a:a[:5])[-1]

@lru_cache(None)
def parity_reflection(m,beta):
    # H and X conjugations are outside this exact zero-state phase.
    c=QuantumCircuit(m);c.x(range(m))
    v=round(4*beta/math.tau)
    assert abs(v*math.tau/4-beta)<1e-12
    c.compose(best_parity({(1<<m)-1:v},4,m,m),inplace=True)
    c.x(range(m));return c

def stream_plan(g,q,seams,coeff):
    # Retain boundary values required later; pay phases at the first
    # block where the operands exist. Last block has no persistent copies.
    roots={a for key in coeff for a in key}
    need=set(g.reachable(roots))|roots
    known=set(range(g.m+2));plan=[];unpaid=set(coeff)
    first=sorted(k for k in unpaid if set(k)<=known);unpaid.difference_update(first)
    peak=0;kept=0
    for index,seam in enumerate(seams):
        if not unpaid:break
        desired=(set(seam['quotient'])|set(seam['outgoing']))&need-known
        # A requested phase root may reside in the local carry DAG.
        live=set();stack=list(desired)
        while stack:
            a=stack.pop()
            if a in known or a in live:continue
            live.add(a);stack.extend(g.nodes[a][1])
        available=known|live
        pay=sorted(k for k in unpaid if set(k)<=available);unpaid.difference_update(pay)
        # q/carry nodes must be retained through intermediate seams for
        # subsequent quotient columns and for cross-boundary phase terms.
        save=sorted(desired) if unpaid and index<len(seams)-1 else []
        if live or pay:
            plan.append((sorted(live),save,pay));peak=max(peak,len(live));kept+=len(save)
        known.update(save)
    assert not unpaid,unpaid
    return first,plan,kept,peak

@lru_cache(None)
def streamed_phase(N,w,K,t,block):
    g,q,seams,coeff=residual_coeff(N,w,K,t,block);m=w-2;M=1<<(K-w)
    first,plan,keep,work=stream_plan(g,q,seams,coeff)
    size=m+keep+work;u=QuantumCircuit(size);c=QuantumCircuit(size)
    ref={i+2:i for i in range(m)};next_wire=m
    def pay(dst,keys,lookup):
        for k in keys:rec.emit_phase(dst,[lookup[a] for a in k],math.tau*coeff[k]/M)
    pay(c,first,ref)
    for live,save,keys in plan:
        local={**ref,**{a:m+keep+i for i,a in enumerate(live)}}
        step=QuantumCircuit(size)
        for k in live:
            op,aa=g.nodes[k];target=local[k]
            if op=='and':step.append(RCCXGate(),[local[a] for a in aa]+[target])
            else:
                for a in aa:
                    if a==1:step.x(target)
                    else:step.cx(local[a],target)
        copy=QuantumCircuit(size)
        for k in save:
            copy.cx(local[k],next_wire);ref[k]=next_wire;next_wire+=1
        # Phase while the local carry is live, then undo the local logic.
        c.compose(step,inplace=True);pay(c,keys,local);c.compose(copy,inplace=True);c.compose(step.inverse(),inplace=True)
        if save:
            u.compose(step,inplace=True);u.compose(copy,inplace=True);u.compose(step.inverse(),inplace=True)
    c.compose(u.inverse(),inplace=True)
    return compact(c,m),dict(kept_boundaries=keep,reused_local_workspace=work,
                            diagonal_terms=len(coeff),boundary_blocks=len(plan))

def make(N,w,K,mode,arm):
    m=w-2;n=2*w-3
    if arm=='compressed_shared':return rec.build(N,w,K,mode,arm)
    if arm=='checkpoint1':return rec.build(N,w,K,mode,arm)
    if arm.startswith('stream'):
        mat=rec.compressed_material(N,w,True);oracle=lambda t:streamed_phase(N,w,K,t,int(arm[-1]))[0]
        reflect=lambda beta:parity_reflection(m,beta)
    else:
        mat=parity_material(N,w) if arm=='parity_all' else rec.compressed_material(N,w,True)
        oracle=lambda t:parity_phase(N,w,K,t)
        reflect=lambda beta:parity_reflection(m,beta)
    steps=[(oracle(t),reflect(beta)) for t,beta in base.SCHEDULES[mode]]
    c=QuantumCircuit(max([n,mat.num_qubits]+[o.num_qubits for o,_ in steps]));c.h(range(m))
    for o,r in steps:
        c.compose(o,qubits=range(o.num_qubits),inplace=True)
        c.h(range(m));c.compose(r,qubits=range(m),inplace=True);c.h(range(m))
    c.compose(mat,qubits=range(mat.num_qubits),inplace=True)
    return compact(c,n)

def scaling_probe():
    out=[];rng=random.Random(113)
    for w in (4,6,8,10,12,16,20,24,32):
        N=(1<<(2*w-1))+3;m=w-2
        for block in (1,2,4):
            for K in (w+1,2*w):
                start=time.perf_counter();c,meta=streamed_phase(N,w,K,1,block);elapsed=time.perf_counter()-start
                old=rec.checkpoint_phase(N,w,K,1,block)
                xs=list(range(1<<m)) if m<=4 else [rng.randrange(1<<m) for _ in range(3)]
                for x in xs:
                    p=(1<<(w-1))+1+2*x;q=N*pow(p,-1,1<<w)%(1<<w)
                    z=sparse(c,x);want=cmath.exp(1j*math.tau*((p*q-N)%(1<<K))/(1<<K))
                    assert set(z)=={x} and abs(z[x]-want)<1e-8,(w,block,K,x,z,want)
                out.append(dict(width=w,block=block,K=K,**meta,phase_qubits=c.num_qubits,old_phase_qubits=old.num_qubits,
                    phase_ops=dict(c.count_ops()),old_phase_ops=dict(old.count_ops()),
                    phase_depth=c.depth(),old_phase_depth=old.depth(),compile_seconds=elapsed,basis_columns_verified=len(xs)))
    return out

def verify_and_build():
    rows=[];aliases=[]
    for N,w in CASES:
        m=w-2;n=2*w-3;full=public_modulus_width(N,w);labels=base.labels_for(N,w,True);assert len(labels)==1<<m
        modes=list(dict.fromkeys([(w,'zero'),(full,'one_halfpi'),(full,'dyadic_echo'),(w+1,'one_pi'),(w+2,'one_halfpi')]+[(k,mode) for a,k,mode in TARGETS if a==N]))
        # Retain original target schedules and fixed additional low-prefix
        # controls; resource-based selection, no success-based selection.
        modes=[(k,mode) for k,mode in modes if k<=full]
        for out,r in labels.items():
            x=out%(1<<m);z=sparse(parity_material(N,w),x)
            assert set(z)=={out} and abs(z[out]-1)<1e-8,(N,x,'material')
            for K in sorted(set([w+1,full]+[k for k,mode in modes])):
                for t in (1,-2,5):
                    want=cmath.exp(1j*math.tau*((t*r)%(1<<K))/(1<<K))
                    for c in (parity_phase(N,w,K,t),streamed_phase(N,w,K,t,1)[0]):
                        z=sparse(c,x);assert set(z)=={x} and abs(z[x]-want)<1e-8,(N,K,t,x,'phase')
        for K,mode in modes:
            a={x:1/math.sqrt(len(labels))+0j for x in labels}
            for t,beta in base.SCHEDULES[mode]:
                a={x:z*cmath.exp(1j*math.tau*((t*labels[x])%(1<<K))/(1<<K)) for x,z in a.items()}
                mean=sum(a.values())/len(a);a={x:z+(cmath.exp(1j*beta)-1)*mean for x,z in a.items()}
                aliases.append(dict(N=N,width=w,modulus_width=K,phase_multiplier=t,**base.summarize_alias(labels,K,t)))
            for arm in ('parity_all','parity_phase','compressed_shared','stream1','stream2'):
                if mode=='zero' and arm.startswith('stream'):continue
                start=time.perf_counter();c=make(N,w,K,mode,arm);gen=time.perf_counter()-start
                v=sparse(c);err=max(abs(v.get(x,0)-a.get(x,0)) for x in set(v)|set(a))
                assert err<1e-8 and all(x<1<<n for x in v),(N,K,mode,arm,err)
                p=sum(abs(v.get(x,0))**2 for x,r in labels.items() if r==0)
                modp=sum(abs(v.get(x,0))**2 for x,r in labels.items() if r%(1<<K)==0)
                good=sum(r==0 for r in labels.values());rounds=len(base.SCHEDULES[mode])
                rows.append((dict(name=f'N{N}_{arm}_K{K}_{mode}',N=N,width=w,arm=arm,mode=mode,
                    prefix_bits=K-w,modulus_width=K,full_prefix_bits=full-w,exact_by_public_bound=K>=full,
                    phase_profile='bilinear',ideal_success=p,ideal_modular_success=modp,
                    ideal_modular_false_positive_probability=max(0,modp-p),baseline_factor_probability=good/len(labels),
                    ideal_exact_grover_same_domain_same_rounds=math.sin((2*rounds+1)*math.asin(math.sqrt(good/len(labels))))**2,
                    data_qubits=n,workspace_qubits=c.num_qubits-n,logical_ops=dict(c.count_ops()),
                    logical_depth=c.depth(),generator_seconds=gen,amplitude_validation_max_error=err,
                    phase_schedule=base.SCHEDULES[mode]),c))
    return rows,aliases

from datetime import datetime,timezone
from qiskit import qpy
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission
from qrr_hardware_provenance import snapshot,attach,sha256
from qrr_cci_topology_carry_reuse import decode,native_stats
from qrr_cci_gsc_clean_state_fold import topology_layout
SHOTS=base.SHOTS;CAP=base.CAP;TWO_CAP=base.TWO_CAP;DEPTH_CAP=base.DEPTH_CAP
def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')

def main():
    d=dict(experiment='CCI_GSC_boundary_residual',research_lead='Chase Lunsford / CaMaLabs',
        utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
        status='PREFLIGHT_PENDING',paid_runtime_authorized=False,simulator_fallback=False,no_postselection=True,
        max_jobs=1,max_execution_time_seconds_per_job=CAP,shots_per_circuit=SHOTS,native_twoq_cap=TWO_CAP,
        comparison='Exact low-column residual cancellation, streaming phase at carry boundaries, and fused parity synthesis vs previous shared CABR. Identical public phase schedules and hardware caps.')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return 1
    try:
        d['boundary_residual_scaling_probe']=scaling_probe();save(d)
        rows,aliases=verify_and_build()
        d['phase_alias_audit']=aliases;d['archived_baselines']=base.archive_baselines();d['prior_cabr_receipt']='results/real_qpu/cci_gsc_cabr_recycled/receipt_52012980327.json'
        d['ideal']=[s for s,c in rows];save(d)
        print(json.dumps(dict(validation='PASS',ideal=d['ideal'],phase_alias_audit=aliases),default=str),flush=True)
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
            if c.num_qubits>b.num_qubits:
                skipped.append(dict(s,reason='Logical circuit exceeds backend qubit count'));continue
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
            key=(s['N'],s['arm'],s['prefix_bits'],s['mode'],s['phase_profile'])
            if key not in best or (s['native_twoq'],s['native_depth'])<(pre[best[key]]['native_twoq'],pre[best[key]]['native_depth']):best[key]=i
        # Select by predeclared cases and resource costs, never outcomes.
        targets=TARGETS
        pinned=[]
        def pick(N,K,mode,arms):
            group=[i for i in best.values() if pre[i]['N']==N and pre[i]['arm'] in arms and pre[i]['modulus_width']==K and pre[i]['mode']==mode]
            if group:pinned.append(min(group,key=lambda i:(pre[i]['native_twoq'],pre[i]['native_depth'],pre[i]['arm'])))
        for N,K,mode in targets:
            pick(N,K,mode,('parity_all','parity_phase'))
            pick(N,K,mode,('compressed_shared',))
            pick(N,K,mode,('stream1','stream2'))
        for N,w in reversed(CASES):
            full=public_modulus_width(N,w)
            pick(N,w,'zero',('parity_all','parity_phase'))
            pick(N,w+1,'one_pi',('parity_all','parity_phase'))
            pick(N,w+2,'one_halfpi',('parity_all','parity_phase'))
            pick(N,full,'one_halfpi',('parity_all','parity_phase'))
            pick(N,full,'dyadic_echo',('parity_all','parity_phase'))
        extra=sorted(best.values(),key=lambda i:(not pre[i]['arm'].startswith('parity'),-pre[i]['width'],pre[i]['native_twoq'],pre[i]['native_depth'],pre[i]['name']))
        indices=list(dict.fromkeys(pinned+extra))[:32]
        d['retrospective_pinned_controls']=[pre[i]['name'] for i in pinned]
        d['requested_targets']=targets
        selected=set(indices)
        d['resource_feasible_not_submitted']=[s for i,s in enumerate(pre) if i not in selected]
        pre=[pre[i] for i in indices];cs=[cs[i] for i in indices]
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
            mod_hits=sum(v for bit,v in counts.items() if (math.prod(decode(int(bit,2),s['width']))-s['N'])%(1<<s['modulus_width'])==0)
            p=hits/total;dur=s['estimated_duration_seconds']
            out.append(dict(s,counts=counts,shots=total,correct_pair_count=hits,unconditional_success=p,
                modular_success=mod_hits/total,modular_false_positive_probability=(mod_hits-hits)/total,
                expected_shots_to_success=1/p if p else None,expected_native_twoq_per_success=s['native_twoq']/p if p else None,
                estimated_duration_per_success_seconds=dur/p if p and dur is not None else None))
        d['results']=out;d['status']='MEASURED_REAL_QPU';save(d);print(json.dumps(d,default=str),flush=True)
        return 0
    except Exception as e:
        d.update(status='STOPPED_NO_RETRY',reason=type(e).__name__+': '+str(e)[:400]);save(d)
        print(json.dumps(d,default=str),flush=True);return 1
if __name__=='__main__':raise SystemExit(main())
