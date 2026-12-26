"""CABR-style coherent boundary carry DAG and bounded symbolic GSC.
Public N and width only; no factor labels or truth tables enter compilation.
"""
import math, time, random, cmath, json, os
from pathlib import Path
from collections import Counter
from functools import lru_cache
import qrr_cci_gsc_symbolic_targeted as base
from qiskit import QuantumCircuit
from qrr_cci_gsc_clean_state_fold import compact, sparse, phase_zero, public_modulus_width, toggle

OUT=Path('results/real_qpu/cci_gsc_cabr_stitched')
LOCAL_CAP=4  # fixed cap on candidate variables for full ANF expansion

class CarryGraph:
    def __init__(self,m):
        self.m=m
        self.nodes={}
        self.cache={}
        self.frozen=set(range(m+2))
    def intern(self,op,args):
        key=(op,tuple(args))
        if key not in self.cache:
            k=self.m+2+len(self.nodes)
            self.cache[key]=k
            self.nodes[k]=key
        return self.cache[key]
    def xor(self,*args):
        # Collapse affine expressions inside a block, but retain shared
        # quotient/carry interfaces from earlier blocks as coherent wires.
        live=set()
        for a in args:
            terms=self.nodes[a][1] if a in self.nodes and a not in self.frozen and self.nodes[a][0]=='xor' else (a,)
            for t in terms:
                if t:live.symmetric_difference_update((t,))
        # Bound local fan-in too, to avoid re-expanding a shared parity
        # expression into a long physical CX chain.
        if len(live)>4:
            live=set()
            for a in args:
                if a:live.symmetric_difference_update((a,))
        if not live:return 0
        if len(live)==1:return next(iter(live))
        return self.intern('xor',sorted(live))
    def and_(self,a,b):
        if a==0 or b==0:return 0
        if a==1:return b
        if b==1 or a==b:return a
        if self.nodes.get(a)==('xor',(1,b)) or self.nodes.get(b)==('xor',(1,a)):return 0
        return self.intern('and',sorted((a,b)))
    def add_bit(self,s,t):
        out=[]
        for a in s:
            out.append(self.xor(a,t))
            t=self.and_(a,t)
        # width bound chosen from maximal column sum, no overflow
        return out
    def reachable(self,roots):
        need=set();stack=list(roots)
        while stack:
            k=stack.pop()
            if k not in self.nodes or k in need:continue
            need.add(k);stack.extend(self.nodes[k][1])
        return sorted(need)
    def evaluate(self,roots,x):
        v={0:0,1:1,**{i+2:(x>>i)&1 for i in range(self.m)}}
        for k in self.reachable(roots):
            op,args=self.nodes[k]
            if op=='xor':v[k]=sum(v[a] for a in args)%2
            else:v[k]=v[args[0]]&v[args[1]]
        return [v[q] for q in roots]
    def anf(self,roots):
        # bounded algebraic normal form; no basis enumeration or fitting
        if self.m>LOCAL_CAP:raise ValueError('local support cap')
        v={0:frozenset(),1:frozenset((0,)),**{i+2:frozenset((1<<i,)) for i in range(self.m)}}
        for k in self.reachable(roots):
            op,args=self.nodes[k];s=set()
            if op=='xor':
                for a in args:s.symmetric_difference_update(v[a])
            else:
                for a in v[args[0]]:
                    for b in v[args[1]]:s.symmetric_difference_update((a|b,))
            v[k]=frozenset(s)
        return tuple(v[r] for r in roots)

@lru_cache(None)
def quotient_graph(N,w,block=2):
    assert N%2 and block>=1 and w>=3
    m=w-2;g=CarryGraph(m)
    p=[1]+list(range(2,m+2))+[1]
    q=[1]
    # Product bit zero is already 1. Each column derives q[k] from
    # parity of incoming carry + known cross-products. Retain the
    # remaining binary carry as the next column's clean interface.
    carry=[0]*(w.bit_length()+1)
    seams=[]
    for start in range(1,w,block):
        stop=min(w,start+block);incoming=tuple(carry)
        for k in range(start,stop):
            s=carry[:]
            for i in range(1,k+1):
                s=g.add_bit(s,g.and_(p[i],q[k-i]))
            q.append(g.xor(s[0],(N>>k)&1))
            # (s + q[k]) div 2; when N[k]=1 there is no carry from bit 0.
            upper=s[1:]+[0]
            carry=g.add_bit(upper,s[0]) if not ((N>>k)&1) else upper
        g.frozen.update(q);g.frozen.update(carry)
        seams.append(dict(start=start,stop=stop,incoming=list(incoming),
                          outgoing=list(carry),quotient=list(q[start:stop])))
    return g,tuple(q),seams

def local_material(N,w,block):
    m=w-2;n=2*w-3;g,q,_=quotient_graph(N,w,block)
    polys=g.anf(q[1:]);uses=Counter(a for poly in polys for a in poly)
    # Cache a common nonlinear monomial only when a conservative logical
    # entangling-gate proxy predicts savings (and erase it afterwards).
    def proxy(k):return 6*(k-1)**2 if k>=2 else k
    shared=sorted(a for a,k in uses.items() if a.bit_count()>=2 and
                  k*proxy(a.bit_count())>2*proxy(a.bit_count())+k)
    c=QuantumCircuit(n+len(shared));cache={a:n+i for i,a in enumerate(shared)}
    wires=lambda mask:[i for i in range(m) if (mask>>i)&1]
    for a,t in cache.items():toggle(c,wires(a),t)
    for j,poly in enumerate(polys):
        for a in sorted(poly):
            toggle(c,[cache[a]] if a in cache else wires(a),m+j)
    for a,t in reversed(list(cache.items())):toggle(c,wires(a),t)
    return c

def compute_graph(g,roots,data):
    live=g.reachable(roots);c=QuantumCircuit(data+len(live))
    ref={i+2:i for i in range(g.m)}
    ref.update({k:data+i for i,k in enumerate(live)})
    for k in live:
        op,aa=g.nodes[k];t=ref[k]
        if op=='xor':
            for a in aa:
                if a==1:c.x(t)
                else:c.cx(ref[a],t)
        else:c.ccx(ref[aa[0]],ref[aa[1]],t)
    return c,ref

def dag_material(N,w,block):
    g,q,_=quotient_graph(N,w,block);m=w-2;n=2*w-3
    u,ref=compute_graph(g,q[1:],n);c=u.copy()
    for j,a in enumerate(q[1:]):
        if a==1:c.x(m+j)
        elif a:c.cx(ref[a],m+j)
    c.compose(u.inverse(),inplace=True)
    return c

def local_phase(N,w,K,t,block):
    # Convert bounded GF(2) ANF quotient bits to integer Boolean polynomials
    # and build the exact product phase. All coefficients are algebraic.
    m=w-2;M=1<<K;g,q,_=quotient_graph(N,w,block)
    def add(a,b):
        c=a.copy()
        for k,v in b.items():c[k]=(c.get(k,0)+v)%M
        return {k:v for k,v in c.items() if v}
    def mul(a,b):
        c={}
        for i,x in a.items():
            for j,y in b.items():c[i|j]=(c.get(i|j,0)+x*y)%M
        return {k:v for k,v in c.items() if v}
    def integer(poly):
        a={}
        for k in sorted(poly):
            b={k:1};a=add(add(a,b),{i:-2*v for i,v in mul(a,b).items()})
        return a
    Q={}
    for j,poly in enumerate(g.anf(q)):
        Q=add(Q,{k:v*(1<<j) for k,v in integer(poly).items()})
    P={0:(1<<(w-1))+1,**{1<<i:1<<(i+1) for i in range(m)}}
    R=add(mul(P,Q),{0:-N});c=QuantumCircuit(m)
    for mask,v in sorted(R.items()):
        a=math.tau*((t*v)%M)/M
        if not a:continue
        wires=[i for i in range(m) if mask>>i&1]
        if not wires:c.global_phase+=a
        elif len(wires)==1:c.p(a,wires[0])
        elif len(wires)==2:c.cp(a,*wires)
        else:c.mcp(a,wires[:-1],wires[-1])
    return c

def dag_phase(N,w,K,t,block):
    # Shared carry DAG, exact bilinear diagonal, reverse compute.
    # No full-support polynomial expansion beyond LOCAL_CAP.
    g,q,_=quotient_graph(N,w,block);m=w-2
    p=[1]+list(range(2,m+2))+[1];M=1<<K
    coeff=Counter()
    for i,a in enumerate(p):
        for j,b in enumerate(q):
            if not a or not b:continue
            key=tuple(sorted(set((a,b))-{1}))
            coeff[key]+=1<<(i+j)
    coeff[()]-=N
    coeff={k:(t*v)%M for k,v in coeff.items() if (t*v)%M}
    roots={a for key in coeff for a in key}
    u,ref=compute_graph(g,roots,m);c=u.copy()
    for key,v in sorted(coeff.items()):
        a=math.tau*v/M
        if not key:c.global_phase+=a
        elif len(key)==1:c.p(a,ref[key[0]])
        else:c.cp(a,ref[key[0]],ref[key[1]])
    c.compose(u.inverse(),inplace=True)
    return c

def stitched(N,w,K,mode,arm):
    m=w-2;n=2*w-3
    block=4 if arm=='stitched_block4' else 2
    local=m<=LOCAL_CAP and arm!='stitched_dag'
    mat=(local_material if local else dag_material)(N,w,block)
    oracles=[((local_phase if local else dag_phase)(N,w,K,t,block),beta) for t,beta in base.SCHEDULES[mode]]
    c=QuantumCircuit(max([mat.num_qubits]+[n+o.num_qubits-m for o,_ in oracles]))
    c.h(range(m))
    for o,beta in oracles:
        c.compose(o,qubits=list(range(m))+list(range(n,n+o.num_qubits-m)),inplace=True)
        c.h(range(m));phase_zero(c,list(range(m)),beta);c.h(range(m))
    c.compose(mat,qubits=range(mat.num_qubits),inplace=True)
    return compact(c,n)

def scaling_probe():
    rows=[];rng=random.Random(9173)
    for w in (3,4,5,6,8,10,12,16,20,24,32):
        N=(1<<(2*w-1))+3;m=w-2
        for block in (2,4):
            start=time.perf_counter()
            g,q,seams=quotient_graph(N,w,block);live=g.reachable(q)
            compile_s=time.perf_counter()-start
            xs=list(range(1<<m)) if m<=8 else [rng.randrange(1<<m) for _ in range(64)]
            for x in xs:
                p=(1<<(w-1))+1+2*x
                got=sum(v<<i for i,v in enumerate(g.evaluate(q,x)))
                assert got==N*pow(p,-1,1<<w)%(1<<w),(w,block,x,got)
            start=time.perf_counter()
            material=local_material(N,w,block) if m<=LOCAL_CAP else dag_material(N,w,block)
            phase=local_phase(N,w,2*w,1,block) if m<=LOCAL_CAP else dag_phase(N,w,2*w,1,block)
            rows.append(dict(width=w,block=block,candidate_bits=m,dag_nodes=len(g.nodes),reachable_nodes=len(live),
                seam_count=len(seams),boundary_live_counts=[len(set(s['outgoing'])-{0,1}) for s in seams],
                graph_seconds=compile_s,circuit_compile_seconds=time.perf_counter()-start,
                arithmetic_columns_verified=len(xs),mode='bounded_anf' if m<=LOCAL_CAP else 'carry_dag',
                material_qubits=material.num_qubits,material_ops=dict(material.count_ops()),material_depth=material.depth(),
                phase_qubits=phase.num_qubits,phase_ops=dict(phase.count_ops()),phase_depth=phase.depth()))
    return rows

TARGETS=[(143,8,'dyadic_echo'),(91,8,'one_halfpi'),(143,8,'one_halfpi'),
         (1591,11,'harmonic5_1'),(209,9,'one_halfpi'),(1517,7,'harmonic5_0')]
ARMS=('stitched_block2','stitched_block4','stitched_dag','direct_symbolic','direct_conditioned')
def verify_and_build():
    rows=[];aliases=[]
    for N,w in base.CASES:
        m=w-2;n=2*w-3;full=public_modulus_width(N,w)
        labels=base.labels_for(N,w,True);all_labels=base.labels_for(N,w,False)
        assert len(labels)==1<<m
        for block in (2,4):
            g,q,seams=quotient_graph(N,w,block)
            mats=[dag_material(N,w,block)]
            if m<=LOCAL_CAP:mats.append(local_material(N,w,block))
            for x in range(1<<m):
                p=(1<<(w-1))+1+2*x;v=N*pow(p,-1,1<<w)%(1<<w)
                out=x+((v>>1)<<m);assert out in labels
                for mat in mats:
                    z=sparse(mat,x);assert set(z)=={out} and abs(z[out]-1)<1e-8,(N,block,x,'material')
            for K in sorted(set([w+1,full]+[k for a,k,_ in TARGETS if a==N])):
                for t in (1,-2,5):
                    ps=[dag_phase(N,w,K,t,block),local_phase(N,w,K,t,block)]
                    for out,r in labels.items():
                        x=out% (1<<m);want=cmath.exp(1j*math.tau*((t*r)%(1<<K))/(1<<K))
                        for cp in ps:
                            z=sparse(cp,x)
                            assert set(z)=={x} and abs(z[x]-want)<1e-8,(N,K,t,block,x,'phase')
                    a=base.summarize_alias(labels,K,t)
                    if K==full and t==1:assert a['false_alias_count']==0
                    aliases.append(dict(N=N,width=w,block=block,modulus_width=K,phase_multiplier=t,
                                        phase_basis_columns_verified=len(labels),**a))
        schedules=list(dict.fromkeys([(w,'zero'),(full,'one_halfpi'),(full,'dyadic_echo')]+[(k,mode) for a,k,mode in TARGETS if a==N]))
        for K,mode in schedules:
            a={x:1/math.sqrt(len(labels))+0j for x in labels}
            for t,beta in base.SCHEDULES[mode]:
                a={x:z*cmath.exp(1j*math.tau*((t*labels[x])%(1<<K))/(1<<K)) for x,z in a.items()}
                mean=sum(a.values())/len(a);a={x:z+(cmath.exp(1j*beta)-1)*mean for x,z in a.items()}
            for arm in ARMS:
                start=time.perf_counter()
                c=stitched(N,w,K,mode,arm) if arm.startswith('stitched') else base.make(N,w,K,mode,arm)
                gen=time.perf_counter()-start;v=sparse(c)
                err=max(abs(v.get(x,0)-a.get(x,0)) for x in set(v)|set(a))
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
        c=base.make(N,w,full,'one_pi','grover_structural');v=sparse(c)
        good=sum(r==0 for r in all_labels.values());p=sum(abs(v.get(x,0))**2 for x,r in all_labels.items() if r==0)
        expect=math.sin(3*math.asin(math.sqrt(good/len(all_labels))))**2
        assert abs(p-expect)<1e-8 and all(x<1<<n for x in v)
        rows.append((dict(name=f'N{N}_grover_structural_K{full}_one_pi',N=N,width=w,arm='grover_structural',
            mode='one_pi',prefix_bits=full-w,modulus_width=full,phase_profile='exact_product_marker',
            data_qubits=n,workspace_qubits=c.num_qubits-n,logical_ops=dict(c.count_ops()),logical_depth=c.depth(),
            ideal_success=p,baseline_factor_probability=good/len(all_labels)),c))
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
    d=dict(experiment='CCI_GSC_CABR_stitched',research_lead='Chase Lunsford / CaMaLabs',
        utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
        status='PREFLIGHT_PENDING',paid_runtime_authorized=False,simulator_fallback=False,no_postselection=True,
        max_jobs=1,max_execution_time_seconds_per_job=CAP,shots_per_circuit=SHOTS,native_twoq_cap=TWO_CAP,
        comparison='CABR-style carry interfaces, bounded ANF and shared DAG versus deferred symbolic, direct conditioned and structural Grover. No factor-dependent phase choice; identical resource caps.')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return 1
    try:
        d['stitched_scaling_probe']=scaling_probe();save(d)
        rows,aliases=verify_and_build()
        d['phase_alias_audit']=aliases;d['archived_baselines']=base.archive_baselines()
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
            pick(N,K,mode,('stitched_block2','stitched_block4'))
            pick(N,K,mode,('direct_symbolic',))
            pick(N,K,mode,('direct_conditioned',))
        for N,w in base.CASES:
            full=public_modulus_width(N,w)
            pick(N,full,'dyadic_echo',('stitched_block2','stitched_block4'))
            pick(N,full,'one_halfpi',('stitched_block2','stitched_block4'))
            pick(N,w,'zero',('stitched_block2','stitched_block4'))
            pick(N,full,'one_pi',('grover_structural',))
        extra=sorted(best.values(),key=lambda i:(not pre[i]['arm'].startswith('stitched'),-pre[i]['width'],pre[i]['native_twoq'],pre[i]['native_depth'],pre[i]['name']))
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
