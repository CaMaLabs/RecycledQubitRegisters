"""GSC/CABR clean checkpoint recycling and shared nonlinear synthesis.
Only public N and bit widths enter circuit construction. No factor predicates,
candidate truth table synthesis, phase optimization from solutions, or resets.
"""
import math,time,random,cmath,json,os
from pathlib import Path
from collections import Counter
from functools import lru_cache
from qiskit import QuantumCircuit
from qiskit.circuit.library import RCCXGate
import qrr_cci_gsc_cabr_stitched as prior
from qrr_cci_gsc_symbolic_targeted import CASES as OLD_CASES
from qrr_cci_gsc_clean_state_fold import compact,sparse,phase_zero,public_modulus_width,toggle
base=prior.base
OUT=Path('results/real_qpu/cci_gsc_cabr_recycled')
MAX_LOCAL=6
CASES=OLD_CASES+[(5293,7),(17947,8)]
TARGETS=prior.TARGETS+[(5293,14,'one_halfpi'),(17947,16,'one_halfpi')]

def checkpoint_plan(g,q,seams):
    # Store only boundary values with descendants in the quotient DAG.
    # Within each block all temp nodes are uncomputed after the copy.
    needed=set(g.reachable(q))|set(q)
    known=set(range(g.m+2));plan=[];maxwork=0;kept=0
    for seam in seams:
        wanted=sorted((set(seam['quotient'])|set(seam['outgoing']))&needed-known)
        live=set();stack=wanted[:]
        while stack:
            a=stack.pop()
            if a in known or a in live:continue
            assert a in g.nodes
            live.add(a);stack.extend(g.nodes[a][1])
        if not wanted:continue
        plan.append((sorted(live),wanted))
        maxwork=max(maxwork,len(live));kept+=len(wanted);known.update(wanted)
    assert set(q)<=known
    return plan,kept,maxwork

@lru_cache(None)
def checkpoint_compute(N,w,block):
    g,q,seams=prior.quotient_graph(N,w,block);m=w-2
    plan,keep,work=checkpoint_plan(g,q,seams)
    c=QuantumCircuit(m+keep+work);ref={i+2:i for i in range(m)};next_wire=m
    for live,wanted in plan:
        local={**ref,**{a:m+keep+i for i,a in enumerate(live)}}
        # The local compute/uncompute is exact, including relative phase:
        # only copies into fresh keep wires occur between paired gates.
        ops=[]
        def emit(op,aa,target):
            if op=='and':
                t=[local[a] for a in aa]+[target]
                c.append(RCCXGate(),t);ops.append(('r',t))
            else:
                for a in aa:
                    if a==1:c.x(target);ops.append(('x',[target]))
                    else:
                        t=[local[a],target];c.cx(*t);ops.append(('cx',t))
        for k in live:
            op,aa=g.nodes[k];emit(op,aa,local[k])
        for k in wanted:
            c.cx(local[k],next_wire);ref[k]=next_wire;next_wire+=1
        for op,t in reversed(ops):
            if op=='r':c.append(RCCXGate().inverse(),t)
            elif op=='cx':c.cx(*t)
            else:c.x(*t)
    assert next_wire==m+keep
    return c,ref,q,dict(kept_boundaries=keep,reused_local_workspace=work,block_count=len(plan))

def checkpoint_material(N,w,block):
    u,ref,q,_=checkpoint_compute(N,w,block);m=w-2;n=2*w-3
    c=QuantumCircuit(n+u.num_qubits-m);mapping=list(range(m))+list(range(n,c.num_qubits))
    c.compose(u,qubits=mapping,inplace=True)
    for j,a in enumerate(q[1:]):
        if a==1:c.x(m+j)
        elif a:c.cx(mapping[ref[a]],m+j)
    c.compose(u.inverse(),qubits=mapping,inplace=True)
    return compact(c,n)

def phase_coefficients(q,m,w,N,K,t):
    p=[1]+list(range(2,m+2))+[1];M=1<<K;coeff=Counter()
    for i,a in enumerate(p):
        for j,b in enumerate(q):
            if not a or not b:continue
            coeff[tuple(sorted(set((a,b))-{1}))]+=1<<(i+j)
    coeff[()]-=N
    return {k:(t*v)%M for k,v in coeff.items() if (t*v)%M}

def emit_phase(c,wires,a):
    if not wires:c.global_phase+=a
    elif len(wires)==1:c.p(a,wires[0])
    elif len(wires)==2:c.cp(a,*wires)
    else:c.mcp(a,wires[:-1],wires[-1])

def checkpoint_phase(N,w,K,t,block):
    u,ref,q,_=checkpoint_compute(N,w,block);c=u.copy()
    for key,v in sorted(phase_coefficients(q,w-2,w,N,K,t).items()):
        emit_phase(c,[ref[a] for a in key],math.tau*v/(1<<K))
    c.compose(u.inverse(),inplace=True)
    return c

@lru_cache(None)
def bounded_anf(N,w,flip):
    # Symbolic GF(2) substitution, with a fixed six-variable cutoff.
    g,q,_=prior.quotient_graph(N,w,2);m=w-2
    assert m<=MAX_LOCAL
    v={0:frozenset(),1:frozenset((0,))}
    for i in range(m):v[i+2]=frozenset((0,1<<i)) if (flip>>i)&1 else frozenset((1<<i,))
    for k in g.reachable(q):
        op,args=g.nodes[k];s=set()
        if op=='xor':
            for a in args:s.symmetric_difference_update(v[a])
        else:
            for a in v[args[0]]:
                for b in v[args[1]]:s.symmetric_difference_update((a|b,))
        v[k]=frozenset(s)
    return tuple(v[a] for a in q)

@lru_cache(None)
def integer_phase_poly(N,w,K,t,flip):
    m=w-2;M=1<<K
    def add(a,b):
        c=a.copy()
        for k,v in b.items():c[k]=(c.get(k,0)+v)%M
        return {k:v for k,v in c.items() if v}
    def mul(a,b):
        c={}
        for i,x in a.items():
            for j,y in b.items():c[i|j]=(c.get(i|j,0)+x*y)%M
        return {k:v for k,v in c.items() if v}
    Q={}
    for j,poly in enumerate(bounded_anf(N,w,flip)):
        value={}
        for k in sorted(poly):
            b={k:1};value=add(add(value,b),{i:-2*v for i,v in mul(value,b).items()})
        Q=add(Q,{k:v*(1<<j) for k,v in value.items()})
    P={0:(1<<(w-1))+1}
    for i in range(m):
        a=1<<(i+1)
        if (flip>>i)&1:P[0]+=a;P[1<<i]=-a
        else:P[1<<i]=a
    R=add(mul(P,Q),{0:-N})
    return {k:(t*v)%M for k,v in R.items() if (t*v)%M}

def polarities(m):
    # Fixed resource-based sweep. No ideal probabilities are consulted.
    if m<=4:return range(1<<m)
    return sorted({0,(1<<m)-1,*[1<<i for i in range(m)],
                   *[((1<<m)-1)^(1<<i) for i in range(m)],
                   *[(1<<i)|(1<<j) for i in range(m) for j in range(i)]})

def wires(mask,m):return [i for i in range(m) if (mask>>i)&1]
def gate_proxy(k,phase):
    if phase:return 0 if k<=1 else 2 if k==2 else 8 if k==3 else 20 if k==4 else 2**(k+1)
    return 0 if k==0 else 1 if k==1 else 6 if k==2 else 14 if k==3 else 36 if k==4 else 2**(k+1)

def factor_items(items,m,phase,share):
    # items=(monomial mask,payload); pair gadgets cost two paired RCCX.
    # Keep one clean scratch wire and reuse it across disjoint groups.
    left=list(items);groups=[]
    if share:
        pairs=[(1<<i)|(1<<j) for i in range(m) for j in range(i)]
        while left:
            choices=[]
            for pair in pairs:
                selected=[item for item in left if item[0]&pair==pair]
                gain=sum(gate_proxy(k.bit_count(),phase)-gate_proxy(k.bit_count()-1,phase) for k,_ in selected)-6
                if gain>0:choices.append((gain,-pair,pair,selected))
            if not choices:break
            _,_,pair,selected=max(choices,key=lambda z:z[:2])
            groups.append((pair,selected))
            left=[item for item in left if item[0]&pair!=pair]
    cost=sum(gate_proxy(a.bit_count(),phase) for a,_ in left)
    cost+=sum(6+sum(gate_proxy(a.bit_count()-1,phase) for a,_ in group) for _,group in groups)
    return cost,left,groups

def xor_tree(polys,enabled):
    # Build delta outputs in parallel, then recover full quotient via a
    # forward CX tree. Each child may reuse a previously restored output.
    if not enabled:return list(polys),[]
    done={-1};deltas=[None]*len(polys);tree=[]
    def P(j):return frozenset() if j<0 else polys[j]
    while len(done)<len(polys)+1:
        candidates=[]
        for j in range(len(polys)):
            if j in done:continue
            for p in sorted(done):
                delta=P(j)^P(p)
                score=sum(gate_proxy(a.bit_count(),False) for a in delta)+(p>=0)
                candidates.append((score,j,p,delta))
        _,j,p,delta=min(candidates,key=lambda a:a[:3]);deltas[j]=delta
        if p>=0:tree.append((p,j))
        done.add(j)
    return deltas,tree

def synth_items(m,data,flip,left,groups,phase,K=0):
    c=QuantumCircuit(data+bool(groups));aux=data
    for i in wires(flip,m):c.x(i)
    def apply(mask,payload,extra=()):
        ctrl=wires(mask,m)+list(extra)
        if phase:emit_phase(c,ctrl,math.tau*payload/(1<<K))
        else:toggle(c,ctrl,m+payload)
    for mask,value in left:apply(mask,value)
    for pair,items in groups:
        a,b=wires(pair,m);c.append(RCCXGate(),[a,b,aux])
        for mask,value in items:apply(mask^pair,value,(aux,))
        c.append(RCCXGate().inverse(),[a,b,aux])
    for i in wires(flip,m):c.x(i)
    return c

@lru_cache(None)
def compressed_material(N,w,share):
    m=w-2;n=2*w-3;rank=[]
    for flip in polarities(m):
        for use_tree in (False,True):
            polys,tree=xor_tree(bounded_anf(N,w,flip)[1:],use_tree)
            items=[(a,j) for j,poly in enumerate(polys) for a in sorted(poly)]
            for sh in ((False,True) if share else (False,)):
                score,left,groups=factor_items(items,m,False,sh)
                rank.append((score+len(tree),bool(groups),flip,use_tree,sh,left,groups,tree))
    _,_,flip,_,_,left,groups,tree=min(rank,key=lambda a:a[:5])
    c=synth_items(m,n,flip,left,groups,False)
    for p,j in tree:c.cx(m+p,m+j)
    return c

@lru_cache(None)
def compressed_phase(N,w,K,t,share):
    m=w-2;rank=[]
    for flip in polarities(m):
        items=sorted(integer_phase_poly(N,w,K,t,flip).items())
        for sh in ((False,True) if share else (False,)):
            score,left,groups=factor_items(items,m,True,sh)
            rank.append((score,bool(groups),flip,sh,left,groups))
    _,_,flip,_,left,groups=min(rank,key=lambda a:a[:4])
    return synth_items(m,m,flip,left,groups,True,K)

def build(N,w,K,mode,arm):
    m=w-2;n=2*w-3
    if arm in ('stitched_block2','stitched_block4','stitched_dag'):return prior.stitched(N,w,K,mode,arm)
    if arm.startswith('checkpoint'):
        block=int(arm[-1]);mat=checkpoint_material(N,w,block)
        oracle=lambda t:checkpoint_phase(N,w,K,t,block)
    else:
        share=arm=='compressed_shared';mat=compressed_material(N,w,share)
        oracle=lambda t:compressed_phase(N,w,K,t,share)
    steps=[(oracle(t),beta) for t,beta in base.SCHEDULES[mode]]
    # The quotient output register is still zero during the phase oracle.
    # It can be borrowed and returned before final materialization.
    c=QuantumCircuit(max([n,mat.num_qubits]+[o.num_qubits for o,_ in steps]));c.h(range(m))
    for o,beta in steps:
        c.compose(o,qubits=range(o.num_qubits),inplace=True)
        c.h(range(m));phase_zero(c,list(range(m)),beta);c.h(range(m))
    c.compose(mat,qubits=range(mat.num_qubits),inplace=True)
    return compact(c,n)

def scaling_probe():
    result=[];rng=random.Random(173)
    for w in (4,6,8,10,12,16,20,24,32):
        N=(1<<(2*w-1))+3;m=w-2
        for block in (1,2,4):
            start=time.perf_counter();u,ref,q,meta=checkpoint_compute(N,w,block)
            phase=checkpoint_phase(N,w,2*w,1,block);mat=checkpoint_material(N,w,block)
            elapsed=time.perf_counter()-start
            g,_,_=prior.quotient_graph(N,w,block);old=m+len(g.reachable(q))
            # Exact gate-basis checks of compiled circuit, independent modular inverse.
            xs=list(range(1<<m)) if m<=6 else [rng.randrange(1<<m) for _ in range(3)]
            for x in xs:
                p=(1<<(w-1))+1+2*x;v=N*pow(p,-1,1<<w)%(1<<w)
                z=sparse(mat,x);out=x+((v>>1)<<m)
                assert set(z)=={out} and abs(z[out]-1)<1e-8,(w,block,x,'mat')
                z=sparse(phase,x);want=cmath.exp(1j*math.tau*((p*v-N)%(1<<(2*w)))/(1<<(2*w)))
                assert set(z)=={x} and abs(z[x]-want)<1e-8,(w,block,x,'phase')
            result.append(dict(width=w,block=block,**meta,compile_seconds=elapsed,
                phase_qubits=phase.num_qubits,unrecycled_dag_phase_qubits=old,
                phase_ops=dict(phase.count_ops()),phase_depth=phase.depth(),
                material_qubits=mat.num_qubits,material_ops=dict(mat.count_ops()),material_depth=mat.depth(),
                basis_columns_verified=len(xs)))
    return result

def verify_and_build():
    rows=[];aliases=[]
    for N,w in CASES:
        m=w-2;n=2*w-3;full=public_modulus_width(N,w)
        labels=base.labels_for(N,w,True);assert len(labels)==1<<m
        modes=list(dict.fromkeys([(w,'zero'),(full,'one_halfpi'),(full,'dyadic_echo')]+[(k,mode) for a,k,mode in TARGETS if a==N]))
        for K,mode in modes:
            a={x:1/math.sqrt(len(labels))+0j for x in labels}
            for t,beta in base.SCHEDULES[mode]:
                a={x:z*cmath.exp(1j*math.tau*((t*labels[x])%(1<<K))/(1<<K)) for x,z in a.items()}
                mean=sum(a.values())/len(a);a={x:z+(cmath.exp(1j*beta)-1)*mean for x,z in a.items()}
                aliases.append(dict(N=N,width=w,modulus_width=K,phase_multiplier=t,**base.summarize_alias(labels,K,t)))
            arms=['compressed_plain','compressed_shared','stitched_block2','checkpoint1','checkpoint2','checkpoint4']
            # Wider checkpoint circuits are also validated in the scaling probe;
            # avoid running giant multi-round circuits through the QPU transpiler.
            if w>6:arms=['compressed_plain','compressed_shared','checkpoint1','checkpoint2'] 
            for arm in arms:
                start=time.perf_counter();c=build(N,w,K,mode,arm);gen=time.perf_counter()-start
                # Validate the entire coherent amplitude vector, not just probabilities.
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
        # Direct component-wise basis checks guard against a shared final-state mistake.
        for x,r in labels.items():
            i=x%(1<<m)
            for mat in (compressed_material(N,w,True),compressed_material(N,w,False),checkpoint_material(N,w,2)):
                z=sparse(mat,i);assert set(z)=={x} and abs(z[x]-1)<1e-8,(N,i,'material')
            for t in (1,-2,5):
                want=cmath.exp(1j*math.tau*((t*r)%(1<<full))/(1<<full))
                for cp in (compressed_phase(N,w,full,t,True),compressed_phase(N,w,full,t,False),checkpoint_phase(N,w,full,t,2)):
                    z=sparse(cp,i);assert set(z)=={i} and abs(z[i]-want)<1e-8,(N,i,t,'phase')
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
    d=dict(experiment='CCI_GSC_CABR_recycled',research_lead='Chase Lunsford / CaMaLabs',
        utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
        status='PREFLIGHT_PENDING',paid_runtime_authorized=False,simulator_fallback=False,no_postselection=True,
        max_jobs=1,max_execution_time_seconds_per_job=CAP,shots_per_circuit=SHOTS,native_twoq_cap=TWO_CAP,
        comparison='Recycled coherent block checkpoints, mixed-polarity bounded ANF, shared nonlinear pair gadgets, and quotient output XOR trees; matched prior CABR schedule and resource caps.')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return 1
    try:
        d['recycled_scaling_probe']=scaling_probe();save(d)
        rows,aliases=verify_and_build()
        d['phase_alias_audit']=aliases;d['archived_baselines']=base.archive_baselines();d['prior_cabr_receipt']='results/real_qpu/cci_gsc_cabr_stitched/receipt_52004770044.json'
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
            pick(N,K,mode,('compressed_shared','compressed_plain'))
            pick(N,K,mode,('stitched_block2',))
            pick(N,K,mode,('checkpoint1','checkpoint2','checkpoint4'))
        for N,w in reversed(CASES):
            full=public_modulus_width(N,w)
            pick(N,w,'zero',('compressed_shared','compressed_plain'))
            pick(N,full,'one_halfpi',('compressed_shared','compressed_plain'))
            pick(N,full,'dyadic_echo',('compressed_shared','compressed_plain'))
            pick(N,w,'zero',('checkpoint1','checkpoint2','checkpoint4'))
        extra=sorted(best.values(),key=lambda i:(not pre[i]['arm'].startswith('compressed'),-pre[i]['width'],pre[i]['native_twoq'],pre[i]['native_depth'],pre[i]['name']))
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
