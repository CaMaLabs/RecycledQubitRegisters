"""CCI-T/GSC optimal-length dense parity walks, layout search, and width-only CABR.
No factor labels or recovery estimates enter synthesis or layout selection.
"""
import math, os, json, random, time, cmath
from collections import Counter,defaultdict
from pathlib import Path
from datetime import datetime,timezone
from functools import lru_cache
from qiskit import QuantumCircuit,ClassicalRegister,qpy
from qiskit.circuit.library import RCCXGate
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission
from qrr_hardware_provenance import snapshot,attach,sha256
from qrr_cci_topology_carry_reuse import decode,native_stats
import qrr_cci_gsc_carried_frame as frame
import qrr_cci_gsc_terminal_boundary as terminal
import qrr_cci_gsc_cabr_stitched as prior
topo=frame.topo;rec=frame.rec;base=frame.base
OUT=Path('results/real_qpu/cci_gsc_gray_cabr')
CAP=frame.CAP;TWO_CAP=frame.TWO_CAP;DEPTH_CAP=frame.DEPTH_CAP;SHOTS=512
SPECS=[(5293,7,14,'harmonic5_1'),(5293,7,14,'one_pi'),
       (1591,6,11,'harmonic5_1'),(17947,8,8,'zero'),
       (5293,7,8,'one_pi'),(209,5,9,'one_halfpi')]
ARMS=('prior_terminal_relative','gray_terminal_relative','gray_chain_relative','gray_pair_relative')
def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')

def gray_walk(coeff,D,rows,n,order,patch=None,variant=0):
    """Pay each parity once in a triangular non-resetting walk.
    A dense m-bit diagonal needs 2**m-1-m CNOTs (one per unseen parity).
    The return basis remains live through subsequent Hadamards.
    """
    m=len(rows);initial=list(rows);rows=list(rows);c=QuantumCircuit(n)
    solve=topo.basis_solver(initial);groups=defaultdict(dict)
    c.global_phase=math.tau*(coeff.get(0,0)%D)/D
    for a,v in coeff.items():
        if not a or not v%D:continue
        z=solve(a);root=next(i for i in reversed(order) if z>>i&1)
        groups[root][z^(1<<root)]=v%D
    for k in reversed(range(m)):
        root=order[k];pending=groups[root]
        others=order[:k];cur=0
        if cur in pending:c.p(math.tau*pending[cur]/D,root)
        nonzero=set(pending)-{0}
        if not nonzero:continue
        # Gray order has provable dense minimum, greedy helps sparse groups.
        orders=[]
        for seq in (others,list(reversed(others)),sorted(others,key=lambda i:frame.weight(patch,i,root),reverse=True)):
            path=[]
            for j in range(1<<len(seq)):
                g=j^(j>>1);x=sum(((g>>i)&1)<<q for i,q in enumerate(seq))
                if x in nonzero:path.append(x)
            orders.extend([path,list(reversed(path))])
        todo=set(nonzero);state=0;greedy=[]
        while todo:
            v=min(todo,key=lambda x:(sum(frame.weight(patch,i,root) for i in frame.bits(state^x)),x))
            greedy.append(v);todo.remove(v);state=v
        orders.append(greedy)
        def metric(path):
            a=0;score=0;num=0
            for b in path:
                score+=sum(frame.weight(patch,i,root) for i in frame.bits(a^b));num+=(a^b).bit_count();a=b
            return score,num
        rank=sorted(orders,key=lambda path:(metric(path),path))
        path=rank[variant%min(2,len(rank))] if variant else rank[0]
        for goal in path:
            for i in frame.bits(cur^goal):
                assert rows[i]==initial[i]
                c.cx(i,root);rows[root]^=rows[i]
            cur=goal
            assert rows[root]==initial[root]^frame.apply_rows(frame.transpose_rows(initial),goal)
            c.p(math.tau*pending[goal]/D,root)
    return c,rows

def order_candidates(m,patch,seed):
    rng=random.Random(seed);orders=[list(range(m)),list(reversed(range(m)))]
    if patch is not None:orders.append(sorted(range(m),key=lambda a:sum(frame.weight(patch,a,b) for b in range(m) if a!=b)))
    for _ in range(7):
        o=list(range(m));rng.shuffle(o);orders.append(o)
    return list(dict.fromkeys(tuple(o) for o in orders))

def synth_gray(coeff,D,rows,n,patch,seed,variant=0):
    choices=[gray_walk(coeff,D,rows,n,list(o),patch,variant) for o in order_candidates(len(rows),patch,seed)]
    # Compare the prior parity walk without using success probabilities.
    choices.append(frame.free_walk(coeff,D,rows,n,patch,seed))
    rng=random.Random(seed)
    choices.sort(key=lambda a:(frame.cost(a[0],patch),rng.random()))
    if variant==2 and len(choices)>1:return choices[1]
    return choices[0]

def phase_gray(N,w,K,t,rows,n,patch,seed,variant):
    M=1<<(K-w);choices=[]
    for _,_,flip,poly in topo.phase_options(N,w,K,t):
        coeff,D=frame.shifted_coeff(poly,M,flip)
        choices.append(synth_gray(coeff,D,rows,n,patch,seed,variant))
    return min(choices,key=lambda a:frame.cost(a[0],patch))

def reflect_gray(m,beta,rows,n,patch,seed,variant):
    D=4*(1<<(m-1));v=round(4*beta/math.tau)
    coeff={a:-v for a in range(1,1<<m)};coeff[0]=v*(1<<(m-1))
    return synth_gray(coeff,D,rows,n,patch,seed+17,variant)

def reflect_pair(c,m,beta,patch,seed):
    # Pair conjunctions into clean future quotient wires; use an exact
    # phase on group results, then erase every relative compute gate.
    rng=random.Random(seed);n=c.num_qubits;ctrl=list(range(m));scratch=list(range(m,n))
    if m<=2:
        terminal.zero_phase_chain(c,ctrl,scratch,beta);return
    options=[]
    for order in order_candidates(m,patch,seed):
        order=list(order);triples=[];active=[]
        for j in range(m//2):
            a,b=order[2*j:2*j+2];q=scratch[j]
            triples.append([a,b,q]);active.append(q)
        if m%2:active.append(order[-1])
        # approximate native connectivity cost of paired compute and phase.
        val=sum(2*(frame.weight(patch,a,b)+frame.weight(patch,b,q)+frame.weight(patch,a,q)) for a,b,q in triples)
        val+=sum(frame.weight(patch,a,b) for i,a in enumerate(active) for b in active[i+1:])
        options.append((val,rng.random(),triples,active))
    _,_,triples,active=min(options)
    c.x(ctrl)
    for q in triples:c.append(RCCXGate(),q)
    if len(active)==1:c.p(beta,active[0])
    elif len(active)==2:c.cp(beta,*active)
    else:c.mcp(beta,active[:-1],active[-1])
    for q in reversed(triples):c.append(RCCXGate().inverse(),q)
    c.x(ctrl)

def build(N,w,K,mode,arm,patch=None,seed=0,variant=0):
    if arm=='prior_terminal_relative':return terminal.make(N,w,K,mode,'terminal_relative',patch,seed)
    m=w-2;n=2*w-3;c=QuantumCircuit(n);rows=frame.identity(m);c.h(range(m));trace=[]
    for t,beta in base.SCHEDULES[mode]:
        q,rows=phase_gray(N,w,K,t,rows,n,patch,seed,variant);c.compose(q,inplace=True)
        trace.append(dict(stage='gray_oracle',cx=q.count_ops().get('cx',0),rows=rows[:]))
        c.h(range(m));rows=frame.hadamard_frame(rows)
        if arm=='gray_terminal_relative':
            q,rows=reflect_gray(m,beta,rows,n,patch,seed,variant);c.compose(q,inplace=True)
            trace.append(dict(stage='gray_reflection',cx=q.count_ops().get('cx',0),rows=rows[:]))
        elif arm=='gray_pair_relative':
            reflect_pair(c,m,beta,patch,seed);trace.append(dict(stage='pair_reflection',rows=rows[:]))
        else:
            ctr=list(range(m));tmp=list(range(m,n))
            if seed:
                rng=random.Random(seed);rng.shuffle(ctr);rng.shuffle(tmp)
            terminal.zero_phase_chain(c,ctr,tmp,beta);trace.append(dict(stage='chain_reflection',rows=rows[:]))
        c.h(range(m));rows=frame.hadamard_frame(rows)
    # Reuse the fixed affine decoder and lower only the terminal permutation.
    mat,meta=frame.factored_material(N,w,rows,patch,True,seed);mat=terminal.terminal_lower(mat)
    meta['terminal_relative_phase']=True
    if mat.num_qubits>c.num_qubits:
        z=QuantumCircuit(mat.num_qubits);z.compose(c,qubits=range(c.num_qubits),inplace=True);c=z
    c.compose(mat,qubits=range(mat.num_qubits),inplace=True)
    return c,meta,trace

def generic_checkpoint(w,block):
    """Width-only CABR reuse: compute each block, copy live boundary values,
    reverse its local operations and reuse that workspace for next block.
    N stays a coherent input throughout.
    """
    g,p,q,nb,seams=terminal.generic_graph(w,block);d=g.m
    named=[dict(quotient=list(q[start:min(w,start+block)]),outgoing=list(s[1]))
           for start,s in zip(range(1,w,block),seams)]
    plan,keep,work=rec.checkpoint_plan(g,q,named)
    u=QuantumCircuit(d+keep+work);ref={i+2:i for i in range(d)};next_wire=d
    for live,wanted in plan:
        local={**ref,**{a:d+keep+i for i,a in enumerate(live)}}
        v=QuantumCircuit(u.num_qubits)
        for k in live:
            op,aa=g.nodes[k];target=local[k]
            if op=='and':v.append(RCCXGate(),[local[aa[0]],local[aa[1]],target])
            else:
                for a in aa:
                    if a==1:v.x(target)
                    else:v.cx(local[a],target)
        u.compose(v,inplace=True)
        for k in wanted:
            u.cx(local[k],next_wire);ref[k]=next_wire;next_wire+=1
        u.compose(v.inverse(),inplace=True)
    assert next_wire==d+keep
    return u,ref,g,p,q,nb,dict(kept_boundaries=keep,reused_workspace=work,blocks=len(plan))

def generic_recycled(w,block,K=None,t=1):
    K=2*w if K is None else K;mod=1<<K
    u,ref,g,p,q,nb,info=generic_checkpoint(w,block);d=g.m
    n=d+w-1;mat=QuantumCircuit(n+u.num_qubits-d);mapping=list(range(d))+list(range(n,mat.num_qubits))
    mat.compose(u,qubits=mapping,inplace=True)
    for j,a in enumerate(q[1:]):
        if a==1:mat.x(d+j)
        elif a:mat.cx(mapping[ref[a]],d+j)
    mat.compose(u.inverse(),qubits=mapping,inplace=True)
    phase=u.copy();coeff=Counter()
    for i,a in enumerate(p):
        for j,b in enumerate(q):
            if a and b:coeff[tuple(sorted(set((a,b))-{1}))]+=1<<(i+j)
    for j,b in enumerate(nb):coeff[() if b==1 else (b,)]-=1<<j
    for key,v in coeff.items():
        a=t*v%mod
        if a:rec.emit_phase(phase,[ref[k] for k in key],math.tau*a/mod)
    phase.compose(u.inverse(),inplace=True)
    return mat,phase,info

def width_recycling():
    rng=random.Random(32048);out=[]
    for w in (4,6,8,12,16,24,32):
        m=w-2;g,p,q,nb,_=terminal.generic_graph(w,2);old=len(g.reachable(q))
        for block in (1,2,4):
            mat,phase,info=generic_recycled(w,block)
            # Exact circuits retained for all widths; sampled sparse basis checks
            # at wide widths, exhaustive small widths and multiple N values.
            Ns=[(1<<(2*w-2))|1,(1<<(2*w-1))|3,((1<<(2*w))-1)]
            if w==6:Ns.extend([1517,1591])
            checks=0
            for N in Ns:
                xs=range(1<<m) if w<=6 else [0,1,(1<<m)-1,rng.randrange(1<<m)]
                if w>=16:xs=[rng.randrange(1<<m)]
                for x in xs:
                    d=g.m;inp=x|((N>>1)<<m);pp=(1<<(w-1))+1+2*x;qq=N*pow(pp,-1,1<<w)%(1<<w)
                    got=frame.sparse(mat,inp);want=inp|((qq>>1)<<d)
                    assert set(got)=={want} and abs(got[want]-1)<1e-8,(w,block,N,x,'material')
                    got=frame.sparse(phase,inp);want=cmath.exp(1j*math.tau*((pp*qq-N)%(1<<(2*w)))/(1<<(2*w)))
                    assert set(got)=={inp} and abs(got[inp]-want)<1e-8,(w,block,N,x,'phase')
                    checks+=1
            g0,_,qq,_,_=terminal.generic_graph(w,block)
            old_work=len(g0.reachable(qq))
            out.append(dict(width=w,block=block,**info,checked_gate_basis_columns=checks,
                original_workspace=old_work,recycled_workspace=info['kept_boundaries']+info['reused_workspace'],
                original_material_qubits=g0.m+w-1+old_work,new_material_qubits=mat.num_qubits,
                original_phase_qubits=g0.m+old_work,new_phase_qubits=phase.num_qubits,
                material_ops=dict(mat.count_ops()),phase_ops=dict(phase.count_ops())))
    return out

def validate_local():
    # Dense Gray walk resource lower bound and phase correctness in dirty basis.
    checks=0
    for m in range(2,7):
        D=256;coeff={i:(i*13+1)%D for i in range(1,1<<m)};coeff={i:v or 1 for i,v in coeff.items()}
        for order in (list(range(m)),list(reversed(range(m)))):
            c,rows=gray_walk(coeff,D,frame.identity(m),m,order)
            assert c.count_ops().get('cx',0)==(1<<m)-1-m
            for x in range(1<<m):
                v=frame.sparse(c,x);y=frame.apply_rows(rows,x)
                z=cmath.exp(1j*math.tau*sum(k*frame.parity(a&x) for a,k in coeff.items())/D)
                assert set(v)=={y} and abs(v[y]-z)<1e-8,(m,x)
                checks+=1
    ideal=[];bij=0
    for N,w,K,mode in SPECS:
        for arm in ARMS:
            for seed in (0,113):
                c,meta,trace=build(N,w,K,mode,arm,None,seed)
                s=terminal.validate(c,N,w,K,mode,'terminal_relative',meta);s.update(arm=arm,seed=seed,frame_trace=trace)
                ideal.append(s)
                for x in range(1<<(2*w-3)):
                    assert frame.decode_word(frame.encode_word(x,w,meta),w,meta)==x
                    assert frame.encode_word(frame.decode_word(x,w,meta),w,meta)==x
                    bij+=1
    return ideal,checks,bij

def main():
    d=dict(experiment='CCI_GSC_gray_cabr',research_lead='Chase Lunsford / CaMaLabs',
        utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
        status='PREFLIGHT_PENDING',paid_runtime_authorized=False,simulator_fallback=False,no_postselection=True,
        max_jobs=1,shots_per_circuit=SHOTS,native_twoq_cap=TWO_CAP,native_depth_cap=DEPTH_CAP,
        previous_receipt='results/real_qpu/cci_gsc_terminal_boundary/receipt_52027674108.json')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return 1
    try:
        d['width_recycling']=width_recycling();d['ideal'],d['gray_basis_checks'],d['decoder_bijection_checks']=validate_local();save(d)
        print(json.dumps(dict(validation='PASS',gray_basis_checks=d['gray_basis_checks'],width_recycling=d['width_recycling'])),flush=True)
        token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
        if not token:raise RuntimeError('Missing IBM credential')
        opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
        if os.getenv('IBM_QUANTUM_INSTANCE','').strip():opts['instance']=os.getenv('IBM_QUANTUM_INSTANCE').strip()
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service)
        b=service.backend('ibm_fez')
        if b.configuration().simulator is not False or not b.status().operational:raise RuntimeError('Fez unavailable')
        assert_open_plan_submission(service,b);prov=snapshot(b,OUT,'benchmark');d['calibration']=prov
        g,quality,errors=topo.backend_graph(b)
        pre=[];cs=[];skipped=[];audit=[]
        for N,w,K,mode in SPECS:
            n=2*w-3
            # Select candidate synthesis and layouts only by gate resources.
            for arm in ARMS:
                builds=[]
                for seed,variant in ((0,0),(113,0),(509,1),(771,2)):
                    c,meta,tr=build(N,w,K,mode,arm,None,seed,variant)
                    builds.append((c,meta,tr,None,seed,variant,'automatic'))
                hint=builds[0][0]
                layouts=topo.layouts(b,hint,hint.num_qubits,g,quality,errors)
                for li,layout in enumerate(layouts[:3]):
                    if len(layout)<n:continue
                    patch=topo.patch_from(layout,g,errors)
                    c,meta,tr=build(N,w,K,mode,arm,patch,113+li,0)
                    if c.num_qubits==len(layout):builds.append((c,meta,tr,layout,113+li,0,'topology'))
                    else:builds.append((c,meta,tr,None,113+li,0,'topology_auto'))
                items=[]
                for c,meta,tr,layout,sseed,var,policy in builds:
                    s=terminal.validate(c,N,w,K,mode,'terminal_relative',meta);s.update(arm=arm,frame_trace=tr)
                    name=f'N{N}_{arm}_K{K}_{mode}';z=c.copy();cr=ClassicalRegister(n,'meas');z.add_register(cr);z.measure(range(n),cr)
                    seeds=(2075,117,89,13,41,173,313,677) if layout is None else (2075,117,89)
                    for seed in seeds:
                        try:
                            pm=generate_preset_pass_manager(backend=b,optimization_level=3,seed_transpiler=seed,
                                initial_layout=list(layout) if layout is not None else None,routing_method='sabre')
                            isa=attach(pm.run(z),prov);two,depth,used=native_stats(isa)
                            try:dur=float(isa.estimate_duration(b.target,unit='s'))
                            except Exception:dur=None
                            row=dict(s,name=name,seed=seed,synthesis_seed=sseed,synthesis_variant=var,synthesis_policy=policy,
                                     native_twoq=two,native_depth=depth,physical_qubits=used,estimated_duration_seconds=dur)
                            audit.append({k:v for k,v in row.items() if k not in ('decoder','frame_trace')})
                            items.append((row,z,isa))
                        except Exception as e:audit.append(dict(N=N,K=K,mode=mode,arm=arm,seed=seed,reason=type(e).__name__+': '+str(e)[:150]))
                if not items:continue
                row,z,isa=min(items,key=lambda a:(a[0]['native_twoq']>TWO_CAP or a[0]['native_depth']>DEPTH_CAP,
                       a[0]['native_twoq'],a[0]['native_depth'],a[0]['estimated_duration_seconds'] or math.inf))
                for label,qc in [('logical',z),('native',isa)]:
                    with (OUT/f"{row['name']}_{label}.qpy").open('wb') as f:qpy.dump(qc,f)
                if row['native_twoq']>TWO_CAP or row['native_depth']>DEPTH_CAP:skipped.append(dict(row,reason='Common native resource cap'))
                else:pre.append(row);cs.append(isa)
            d.update(preflight_audit=audit,feasible_candidates=pre,skipped=skipped);save(d)
            print(json.dumps(dict(N=N,K=K,mode=mode,feasible=len(pre),skipped=len(skipped))),flush=True)
        # Same 512 shots per feasible predeclared arm; repeat the first alias-free
        # N5293 arm when available (no outcome-driven selection).
        selected=list(range(min(len(pre),24)))
        rep=next((i for i in selected if pre[i]['N']==5293 and pre[i]['modulus_width']==14 and pre[i]['mode']=='harmonic5_1'),None)
        if rep is not None:selected.append(rep)
        pre=[dict(pre[i],replicate=rep is not None and j==len(selected)-1) for j,i in enumerate(selected)]
        cs=[cs[i] for i in selected];d['preflight']=pre;d['circuit_sha256']={p.name:sha256(p) for p in OUT.glob('*.qpy')};save(d)
        if not cs:
            d['status']='PREFLIGHT_ONLY_NO_FEASIBLE_HARDWARE';save(d);print(json.dumps(d,default=str),flush=True);return 0
        sampler=SamplerV2(mode=b,options={'max_execution_time':CAP,'dynamical_decoupling':{'enable':False},'twirling':{'enable_gates':False,'enable_measure':False}})
        assert assert_open_plan_submission(service,b)['open_plan_verified']
        d['status']='SUBMISSION_ATTEMPT';save(d)
        job=sampler.run(cs,shots=SHOTS);d['job_id']=job.job_id();save(d);print(json.dumps(dict(job_id=job.job_id())),flush=True)
        result=job.result(timeout=600);assert len(result)==len(cs);out=[]
        for pub,s in zip(result,pre):
            raw=pub.data.meas.get_counts();total=sum(raw.values());decoded=Counter()
            for bit,v in raw.items():
                x=frame.decode_word(int(bit,2),s['width'],s['decoder']);decoded[format(x,f"0{s['data_qubits']}b")]+=v
            assert sum(decoded.values())==total and len(decoded)==len(raw)
            hits=sum(v for bit,v in decoded.items() if math.prod(decode(int(bit,2),s['width']))==s['N'])
            modhits=sum(v for bit,v in decoded.items() if (math.prod(decode(int(bit,2),s['width']))-s['N'])%(1<<s['modulus_width'])==0)
            p=hits/total;out.append(dict(s,raw_counts=raw,decoded_counts=dict(decoded),shots=total,correct_pair_count=hits,
                unconditional_success=p,modular_success=modhits/total,modular_false_positive_probability=(modhits-hits)/total,
                expected_native_twoq_per_success=s['native_twoq']/p if p else None))
        d['results']=out;d['status']='MEASURED_REAL_QPU';save(d);print(json.dumps(d,default=str),flush=True);return 0
    except Exception as e:
        import traceback
        traceback.print_exc();d.update(status='STOPPED_NO_RETRY',reason=type(e).__name__+': '+str(e)[:400]);save(d)
        print(json.dumps(d,default=str),flush=True);return 1
if __name__=='__main__':raise SystemExit(main())
