"""CCI-T GSC carried parity frames and lossless encoded readout.
All phase constraints remain coherent. Only a fixed invertible affine
measurement-coordinate transform is decoded classically; no modular division,
factor search, or postselection in the decoder.
"""
import math,time,random,cmath,json,os
from pathlib import Path
from collections import Counter,defaultdict
from functools import lru_cache
from datetime import datetime,timezone
from qiskit import QuantumCircuit,ClassicalRegister,qpy
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission
from qrr_hardware_provenance import snapshot,attach,sha256
from qrr_cci_topology_carry_reuse import decode,native_stats
from qrr_cci_gsc_clean_state_fold import sparse,public_modulus_width
import qrr_cci_gsc_topology_parity as topo
old=topo.old;rec=topo.rec;base=topo.base
OUT=Path('results/real_qpu/cci_gsc_carried_frame')
SHOTS=topo.SHOTS;CAP=topo.CAP;TWO_CAP=topo.TWO_CAP;DEPTH_CAP=topo.DEPTH_CAP
SPECS=topo.SPECS
def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')
def bits(x):return topo.bits(x)
def parity(x):return x.bit_count()&1
def identity(n):return [1<<i for i in range(n)]
def apply_rows(rows,x):return sum(parity(a&x)<<i for i,a in enumerate(rows))
def inverse_rows(rows):
    solve=topo.basis_solver(rows)
    return [solve(1<<i) for i in range(len(rows))]
def transpose_rows(rows):
    return [sum(((a>>i)&1)<<j for j,a in enumerate(rows)) for i in range(len(rows))]
def hadamard_frame(rows):
    # H^m U_A = U_{A^{-T}} H^m.
    return transpose_rows(inverse_rows(rows))

def weight(patch,a,b):
    if patch is None:return 1.
    p=patch.paths[a,b]
    return 1+1.6*(len(p)-2)+4*sum(patch.err[tuple(sorted((u,v)))] for u,v in zip(p,p[1:]))
def cost(c,patch):
    cx=[]
    for i in c.data:
        if i.operation.name=='cx':cx.append(tuple(c.find_bit(q).index for q in i.qubits))
    return (sum(weight(patch,*e) for e in cx),len(cx),c.depth(),len(c.data))

def free_walk(coeff,D,rows,n,patch=None,seed=0):
    """Pay diagonal parities and leave the invertible linear basis live.
    Rows are masks in the original candidate coordinates, not measured bits.
    Arbitrary logical CX allowed; topology enters the selection cost.
    """
    m=len(rows);rows=list(rows);c=QuantumCircuit(n);unpaid={a:v%D for a,v in coeff.items() if a and v%D}
    c.global_phase=math.tau*(coeff.get(0,0)%D)/D;rng=random.Random(seed)
    def pay():
        for j,a in enumerate(rows):
            if a in unpaid:c.p(math.tau*unpaid.pop(a)/D,j)
    pay()
    while unpaid:
        solve=topo.basis_solver(rows);rank=[]
        for a in sorted(unpaid):
            support=bits(solve(a));assert len(support)>1
            for root in support:
                others=[i for i in support if i!=root]
                orders=[others,list(reversed(others)),sorted(others,key=lambda i:weight(patch,i,root))]
                for order in orders:
                    seq=[(i,root) for i in order];z=rows[root];hits=set()
                    for i,_ in seq:
                        z^=rows[i]
                        if z in unpaid:hits.add(z)
                    assert z==a and hits
                    q=sum(weight(patch,*e) for e in seq)
                    rank.append(((q/len(hits),len(seq)/len(hits),q,rng.random() if seed else 0,a,root),seq))
        _,seq=min(rank,key=lambda x:x[0])
        for i,j in seq:c.cx(i,j);rows[j]^=rows[i];pay()
    return c,rows

def shifted_coeff(poly,M,flip):
    # y=x XOR flip: a parity with odd overlap with flip is complemented.
    coeff,D=old.parity_coefficients(poly,M);new=Counter()
    for a,v in coeff.items():
        if a and parity(a&flip):new[0]+=v;new[a]-=v
        else:new[a]+=v
    return {a:v%D for a,v in new.items() if v%D},D

def carried_phase(N,w,K,t,rows,n,patch,seed):
    M=1<<(K-w);cs=[]
    for _,_,flip,poly in topo.phase_options(N,w,K,t):
        coeff,D=shifted_coeff(poly,M,flip)
        c,new=free_walk(coeff,D,rows,n,patch,seed);cs.append((c,new))
    return min(cs,key=lambda a:cost(a[0],patch))

def carried_reflection(m,beta,rows,n,patch,seed):
    # 1[x=0]=1 - 2^(1-m) sum_nonzero parity_s(x), exactly on all x.
    D=4*(1<<(m-1));v=round(4*beta/math.tau);assert abs(v*math.tau/4-beta)<1e-12
    coeff={a:-v for a in range(1,1<<m)};coeff[0]=v*(1<<(m-1))
    return free_walk(coeff,D,rows,n,patch,seed)

def frame_amplify(N,w,K,mode,patch=None,seed=0):
    m=w-2;n=2*w-3;c=QuantumCircuit(n);c.h(range(m));rows=identity(m)
    trace=[]
    for t,beta in base.SCHEDULES[mode]:
        q,rows=carried_phase(N,w,K,t,rows,n,patch,seed);c.compose(q,inplace=True)
        trace.append(dict(stage='oracle',rows=rows[:],cx=q.count_ops().get('cx',0)))
        c.h(range(m));rows=hadamard_frame(rows)
        q,rows=carried_reflection(m,beta,rows,n,patch,seed);c.compose(q,inplace=True)
        trace.append(dict(stage='reflection',rows=rows[:],cx=q.count_ops().get('cx',0)))
        c.h(range(m));rows=hadamard_frame(rows)
    return c,rows,trace

def restore_candidate(c,rows,patch):
    rows=list(rows);m=len(rows)
    def cx(a,b):c.cx(a,b);rows[b]^=rows[a]
    for i in range(m):
        if not ((rows[i]>>i)&1):
            j=min((j for j in range(i+1,m) if (rows[j]>>i)&1),key=lambda j:weight(patch,i,j))
            cx(i,j);cx(j,i);cx(i,j)
        for j in range(m):
            if j!=i and (rows[j]>>i)&1:cx(i,j)
    assert rows==identity(m)

def quotient_basis(N,w,mode,strip,seed=0):
    """Invertible output row operations and optional removal of affine terms.
    Every measured n-bit word has a unique canonical n-bit decoding.
    """
    ds=list(rec.bounded_anf(N,w,0)[1:]);ops=[]
    if mode=='tree':
        ds,tree=rec.xor_tree(ds,True)
        # To obtain delta outputs from canonical q, subtract parents in reverse
        # reconstruction order. XOR row operations are their own inverse.
        ops=list(reversed(tree))
    elif mode=='reduce':
        rng=random.Random(seed)
        def proxy(a):
            return sum(rec.gate_proxy(k.bit_count(),False)+1 for k in a if not strip or k.bit_count()>1)
        while True:
            choices=[]
            for i,a in enumerate(ds):
                for j,b in enumerate(ds):
                    if i==j:continue
                    gain=proxy(a)-proxy(a^b)
                    if gain>0:choices.append((-gain,rng.random() if seed else 0,j,i))
            if not choices:break
            _,_,j,i=min(choices);ds[i]=ds[i]^ds[j];ops.append((j,i))
    # Independently reconstruct the public symbolic polynomials to verify
    # the output encoding is invertible; no candidate labels enter synthesis.
    original=list(rec.bounded_anf(N,w,0)[1:]);test=original[:]
    for a,b in ops:test[b]=test[b]^test[a]
    assert test==ds,(N,mode,ops)
    const=[];linear=[];nonlinear=[]
    for a in ds:
        const.append(int(strip and 0 in a))
        linear.append(sum(k for k in a if strip and k.bit_count()==1))
        nonlinear.append(frozenset(k for k in a if not strip or k.bit_count()>1))
    return nonlinear,dict(output_rowops=[list(e) for e in ops],affine_constant=const,affine_linear=linear)

def encoded_material(N,w,rows,patch,strip,seed=0):
    """Terminal H on q, diagonal quotient phase, leave p->q parity tails.
    Those tails turn into diagonal signs after H_q and cannot affect the
    computational measurement. Retain the sign formula for exact validation.
    """
    m=w-2;n=2*w-3;choices=[]
    for basis in ('identity','tree','reduce'):
        ds,meta=quotient_basis(N,w,basis,strip,seed)
        poly={a|(1<<(m+j)):1 for j,d in enumerate(ds) for a in d}
        coeff,D=old.parity_coefficients(poly,2)
        pcoeff={a:v for a,v in coeff.items() if a<(1<<m)}
        c=QuantumCircuit(n);c.h(range(m,n))
        q,P=free_walk(pcoeff,D,rows,n,patch,seed);c.compose(q,inplace=True)
        solve=topo.basis_solver(P);tails=[]
        # Process q groups using only p->q CX, no q->p or q->q mixing.
        for j in range(w-1):
            target=m+j;marker=1<<target
            pending={a^marker:v for a,v in coeff.items() if a&marker}
            assert all(a<(1<<m) for a in pending)
            current=0
            while pending:
                goal=min(pending,key=lambda a:(sum(weight(patch,i,target) for i in bits(solve(a^current))),a))
                for i in bits(solve(goal^current)):c.cx(i,target);current^=P[i]
                assert current==goal;c.p(math.tau*pending.pop(goal)/D,target)
            tails.append(current)
        c.h(range(m,n))
        meta.update(candidate_rows=P,candidate_inverse=inverse_rows(P),terminal_phase_masks=tails,output_basis=basis,
                    affine_stripped=strip,retained_output_terms=sum(len(x) for x in ds),nonlinear_output_terms=sum(a.bit_count()>1 for x in ds for a in x),nonlinear_output_wires=sum(any(a.bit_count()>1 for a in x) for x in ds),active_output_wires=sum(bool(x) for x in ds))
        choices.append((c,meta))
    return min(choices,key=lambda a:cost(a[0],patch))


def substitute_anf(polys,rows,flip):
    # Express original candidate bits x in y=A*x, then y=z XOR flip.
    inv=inverse_rows(rows);lin=[]
    for a in inv:
        q={1<<i for i in bits(a)}
        if parity(a&flip):q.add(0)
        lin.append(q)
    cache={0:frozenset((0,))}
    def mono(a):
        if a not in cache:
            j=(a&-a).bit_length()-1;r=set()
            for u in mono(a^(1<<j)):
                for v in lin[j]:r.symmetric_difference_update((u|v,))
            cache[a]=frozenset(r)
        return cache[a]
    result=[]
    for poly in polys:
        r=set()
        for a in poly:r.symmetric_difference_update(mono(a))
        result.append(frozenset(r))
    return result

def output_reduce(ds,strip,mode):
    ds=list(ds);ops=[]
    if mode=='tree':
        ds,tree=rec.xor_tree(ds,True);ops=list(reversed(tree))
    elif mode=='reduce':
        def cost(a):return sum(rec.gate_proxy(k.bit_count(),False)+1 for k in a if not strip or k.bit_count()>1)
        while True:
            choices=[(cost(ds[i]^ds[j])-cost(ds[i]),j,i) for i in range(len(ds)) for j in range(len(ds)) if i!=j]
            gain,j,i=min(choices)
            if gain>=0:break
            ds[i]=ds[i]^ds[j];ops.append((j,i))
    return ds,ops

def factored_material(N,w,rows,patch,strip,seed):
    """Reversible nonlinear quotient in the carried candidate coordinates.
    Search public affine coordinate changes (at most one extra CX) and
    shared product gates. Quantum output is encoded, not classically divided.
    """
    m=w-2;n=2*w-3;rank=[]
    orig=rec.bounded_anf(N,w,0)[1:]
    frames=[(list(rows),())]
    # A single basis change can greatly simplify high-degree quotient terms.
    for a in range(m):
        for b in range(m):
            if a==b:continue
            R=list(rows);R[b]^=R[a];frames.append((R,((a,b),)))
    # First screen basis candidates by a cheap algebraic cost; bound sweep.
    def proxy(R):
        p=substitute_anf(orig,R,0)
        return sum(rec.gate_proxy(a.bit_count(),False) for d in p for a in d if not strip or a.bit_count()>1)
    frames=sorted(frames,key=lambda f:(proxy(f[0])+sum(weight(patch,*e) for e in f[1]),f[1]))[:5]
    if not any(not e for _,e in frames):frames.append((list(rows),()))
    for R,pre in frames:
        for flip in rec.polarities(m):
            transformed=substitute_anf(orig,R,flip)
            for mode in ('identity','tree','reduce'):
                ds,ops=output_reduce(transformed,strip,mode)
                # Record affine offset in original x coordinates (not z).
                const=[];linear=[];nonlinear=[]
                for d in ds:
                    a=sum(k for k in d if strip and k.bit_count()==1)
                    b=int(strip and 0 in d)^parity(a&flip)
                    mask=0
                    for i in bits(a):mask^=R[i]
                    const.append(b);linear.append(mask)
                    nonlinear.append(frozenset(k for k in d if not strip or k.bit_count()>1))
                items=[(a,j) for j,p in enumerate(nonlinear) for a in sorted(p)]
                for share in (False,True):
                    val,left,groups=rec.factor_items(items,m,False,share)
                    # Gate proxy is a resource-only prior. Score topology for
                    # affine CNOTs, nonlinear alternative via later native preflight.
                    val+=sum(weight(patch,*e) for e in pre)
                    if patch is not None:
                        val+=sum(max(0,weight(patch,bits(a)[0],m+j)-1) for a,j in left if a.bit_count()==1)
                    meta=dict(candidate_rows=R,candidate_inverse=inverse_rows(R),terminal_phase_masks=[0]*(w-1),
                        output_rowops=[list(e) for e in ops],affine_constant=const,affine_linear=linear,
                        output_basis=mode,affine_stripped=strip,retained_output_terms=sum(len(x) for x in nonlinear),nonlinear_output_terms=sum(a.bit_count()>1 for x in nonlinear for a in x),
                        nonlinear_output_wires=sum(any(a.bit_count()>1 for a in x) for x in nonlinear),active_output_wires=sum(bool(x) for x in nonlinear),material_method='shared_anf')
                    rank.append((val,bool(groups),flip,pre,mode,share,left,groups,meta))
    _,_,flip,pre,mode,share,left,groups,meta=min(rank,key=lambda a:a[:6])
    mat=rec.synth_items(m,n,flip,left,groups,False)
    c=QuantumCircuit(mat.num_qubits)
    for a,b in pre:c.cx(a,b)
    c.compose(mat,inplace=True)
    return c,meta

def canonical_decoder(w):
    m=w-2
    return dict(candidate_rows=identity(m),candidate_inverse=identity(m),terminal_phase_masks=[0]*(w-1),
                output_rowops=[],affine_constant=[0]*(w-1),affine_linear=[0]*(w-1),
                output_basis='canonical',affine_stripped=False)

def decode_word(raw,w,meta):
    # This function applies a bijective affine coordinate transform only.
    # It does not use N and has no division, lookup of factors, or rejection.
    m=w-2;x=apply_rows(meta['candidate_inverse'],raw&((1<<m)-1));z=raw>>m
    for j,(a,b) in enumerate(zip(meta['affine_linear'],meta['affine_constant'])):
        z^=(parity(a&x)^b)<<j
    for a,b in reversed(meta['output_rowops']):z^=((z>>a)&1)<<b
    return x|(z<<m)

def encode_word(canonical,w,meta):
    m=w-2;x=canonical&((1<<m)-1);z=canonical>>m
    for a,b in meta['output_rowops']:z^=((z>>a)&1)<<b
    for j,(a,b) in enumerate(zip(meta['affine_linear'],meta['affine_constant'])):
        z^=(parity(a&x)^b)<<j
    return apply_rows(meta['candidate_rows'],x)|(z<<m)

def final_sign(raw,w,meta):
    m=w-2;x=apply_rows(meta['candidate_inverse'],raw&((1<<m)-1));z=raw>>m
    return -1 if parity(sum(parity(a&x)<<j for j,a in enumerate(meta['terminal_phase_masks']))&z) else 1

def make(N,w,K,mode,arm,patch=None,seed=0):
    m=w-2;n=2*w-3
    if arm=='baseline':
        return old.make(N,w,K,mode,'parity_all'),canonical_decoder(w),[]
    c,rows,trace=frame_amplify(N,w,K,mode,patch,seed)
    if arm=='frame_canonical':
        restore_candidate(c,rows,patch);c.compose(old.parity_material(N,w),inplace=True)
        return c,canonical_decoder(w),trace
    if arm in ('readout_only','affine_only'):
        # Restore the candidate frame as a standalone control for final readout encoding.
        restore_candidate(c,rows,patch);rows=identity(m)
    if arm in ('frame_factored','frame_factored_affine'):
        mat,meta=factored_material(N,w,rows,patch,arm=='frame_factored_affine',seed)
    else:mat,meta=encoded_material(N,w,rows,patch,arm in ('frame_affine','affine_only'),seed)
    if mat.num_qubits>c.num_qubits:
        z=QuantumCircuit(mat.num_qubits);z.compose(c,qubits=range(c.num_qubits),inplace=True);c=z
    c.compose(mat,qubits=range(mat.num_qubits),inplace=True)
    return c,meta,trace

def validate(c,N,w,K,mode,arm,meta):
    labels,a=topo.reference(N,w,K,mode);v=sparse(c);n=2*w-3
    assert all(x<1<<n for x in v)
    # Compare full complex amplitudes, including the analytically known
    # terminal diagonal sign; every raw readout word is retained.
    got={decode_word(x,w,meta):z*final_sign(x,w,meta) for x,z in v.items()}
    err=max(abs(got.get(x,0)-a.get(x,0)) for x in set(got)|set(a))
    assert err<1e-8,(N,K,mode,arm,err)
    p=sum(abs(got.get(x,0))**2 for x,r in labels.items() if r==0)
    modp=sum(abs(got.get(x,0))**2 for x,r in labels.items() if r%(1<<K)==0)
    return dict(N=N,width=w,arm=arm,mode=mode,modulus_width=K,prefix_bits=K-w,
        phase_profile='bilinear',ideal_success=p,ideal_modular_success=modp,
        ideal_modular_false_positive_probability=max(0,modp-p),baseline_factor_probability=sum(r==0 for r in labels.values())/len(labels),
        data_qubits=n,workspace_qubits=c.num_qubits-n,logical_ops=dict(c.count_ops()),logical_depth=c.depth(),
        amplitude_validation_max_error=err,decoder=meta)

def local_validation():
    result=[];bijections=0
    for N,w,K,mode in SPECS:
        for arm in ('baseline','frame_canonical','frame_encoded','frame_affine','readout_only','affine_only','frame_factored','frame_factored_affine'):
            c,meta,trace=make(N,w,K,mode,arm)
            r=validate(c,N,w,K,mode,arm,meta);r['frame_trace']=trace;result.append(r)
            # Exhaustive all words, NOT only successful or valid arithmetic words.
            for x in range(1<<(2*w-3)):
                assert decode_word(encode_word(x,w,meta),w,meta)==x,(N,arm,x)
                assert encode_word(decode_word(x,w,meta),w,meta)==x
                bijections+=1
    return result,bijections

def main():
    d=dict(experiment='CCI_GSC_carried_frame',research_lead='Chase Lunsford / CaMaLabs',
        utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
        status='PREFLIGHT_PENDING',paid_runtime_authorized=False,simulator_fallback=False,no_postselection=True,
        max_jobs=1,max_execution_time_seconds_per_job=CAP,shots_per_circuit=SHOTS,native_twoq_cap=TWO_CAP,
        previous_receipt='results/real_qpu/cci_gsc_topology_parity/receipt_52021869369.json',
        comparison='Carry inverse-transpose parity frame through full H layers; final lower-triangular phase tails and invertible affine readout vs canonical control. Every raw word decoded by fixed bijection, no factor-dependent decode.')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return 1
    try:
        d['ideal'],d['decoder_bijection_checks']=local_validation();save(d)
        print(json.dumps(dict(validation='PASS',rows=len(d['ideal']),decoder_bijection_checks=d['decoder_bijection_checks'])),flush=True)
        token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
        if not token:raise RuntimeError('Missing IBM credential')
        opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
        if os.getenv('IBM_QUANTUM_INSTANCE','').strip():opts['instance']=os.getenv('IBM_QUANTUM_INSTANCE').strip()
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service)
        b=service.backend('ibm_fez')
        if b.configuration().simulator is not False or not b.status().operational:raise RuntimeError('Fez unavailable')
        assert_open_plan_submission(service,b);prov=snapshot(b,OUT,'benchmark');d['calibration']=prov
        g,quality,errors=topo.backend_graph(b);pre=[];cs=[];skipped=[];audit=[]
        for N,w,K,mode in SPECS:
            n=2*w-3;baseline,_,_=make(N,w,K,mode,'baseline')
            patches=topo.layouts(b,baseline,n,g,quality,errors)
            builds=[]
            print(json.dumps(dict(N=N,K=K,mode=mode,patch_count=len(patches))),flush=True)
            # All variants get identical automatic seeds and up to two connected
            # calibrated placements; topology-aware synthesis is an extra option.
            for arm in ('baseline','frame_canonical','frame_encoded','frame_affine','readout_only','affine_only','frame_factored','frame_factored_affine'):
                c,meta,trace=make(N,w,K,mode,arm);builds.append((arm,c,meta,trace,None,'automatic'))
                if c.num_qubits==n:
                    for l in patches[:2]:builds.append((arm,c,meta,trace,l,'fixed'))
                if arm.startswith('frame') and patches:
                    l=patches[0];P=topo.patch_from(l,g,errors)
                    q,md,tr=make(N,w,K,mode,arm,P,113)
                    if q.num_qubits==n:builds.append((arm,q,md,tr,l,'topology_synthesis'))
                    else:builds.append((arm,q,md,tr,None,'topology_synthesis_auto_layout'))
            # Prior hybrid parity phase/material arm is a matched canonical control.
            alt=old.make(N,w,K,mode,'parity_phase')
            for l in [None]+(patches[:2] if alt.num_qubits==n else []):
                builds.append(('baseline',alt,canonical_decoder(w),[],l,'parity_phase'))
            by_arm=defaultdict(list)
            for arm,c,meta,trace,layout,policy in builds:
                stat=validate(c,N,w,K,mode,arm,meta);stat.update(layout=list(layout) if layout is not None else None,
                     synthesis_policy=policy,frame_trace=trace)
                name=f'N{N}_{arm}_K{K}_{mode}'
                z=c.copy();cr=ClassicalRegister(n,'meas');z.add_register(cr);z.measure(range(n),cr)
                for seed in ((2075,117,89) if layout is None else (2075,117)):
                    try:
                        t=time.perf_counter()
                        pm=generate_preset_pass_manager(backend=b,optimization_level=3,seed_transpiler=seed,
                            initial_layout=list(layout) if layout is not None else None,routing_method='sabre')
                        isa=attach(pm.run(z),prov);two,depth,used=native_stats(isa)
                        row=dict(stat,name=name,seed=seed,native_twoq=two,native_depth=depth,physical_qubits=used,
                                 transpile_seconds=time.perf_counter()-t)
                        try:row['estimated_duration_seconds']=float(isa.estimate_duration(b.target,unit='s'))
                        except Exception:row['estimated_duration_seconds']=None
                        # Prefer feasible over infeasible then select by resource
                        # metrics; avoid gate-only choices that miss depth cap.
                        audit.append({k:v for k,v in row.items() if k not in ('decoder','frame_trace')});by_arm[arm].append((row,z,isa))
                    except Exception as e:audit.append(dict(stat,name=name,seed=seed,reason=type(e).__name__+': '+str(e)[:200]))
            for arm,items in by_arm.items():
                row,z,isa=min(items,key=lambda a:(a[0]['native_twoq']>TWO_CAP or a[0]['native_depth']>DEPTH_CAP,
                           a[0]['native_twoq'],a[0]['native_depth'],a[0]['estimated_duration_seconds'] or math.inf))
                for label,qc in [('logical',z),('native',isa)]:
                    with (OUT/f"{row['name']}_{label}.qpy").open('wb') as f:qpy.dump(qc,f)
                if row['native_twoq']>TWO_CAP or row['native_depth']>DEPTH_CAP:
                    skipped.append(dict(row,reason='Common native resource cap'));continue
                pre.append(row);cs.append(isa)
            d.update(preflight_audit=audit,feasible_candidates=pre,skipped=skipped);save(d)
        selected=[]
        pinned=[(1591,11,'harmonic5_1'),(5293,8,'one_pi'),(1591,7,'one_pi'),
                (5293,14,'one_halfpi'),(143,8,'dyadic_echo'),(209,9,'one_halfpi'),
                (1517,7,'harmonic5_0'),(91,8,'one_halfpi')]
        def pick(N,K,mode,arms):
            group=[i for i,r in enumerate(pre) if r['N']==N and r['modulus_width']==K and r['mode']==mode and r['arm'] in arms]
            if group:selected.append(min(group,key=lambda i:(pre[i]['native_twoq'],pre[i]['native_depth'])))
        for N,K,mode in pinned:
            pick(N,K,mode,('frame_encoded','readout_only','frame_factored'))
            pick(N,K,mode,('frame_affine','affine_only','frame_factored_affine'))
            pick(N,K,mode,('baseline','frame_canonical'))
        for N,w,K,mode in SPECS:
            pick(N,K,mode,('frame_encoded','readout_only','frame_factored'))
            pick(N,K,mode,('frame_affine','affine_only','frame_factored_affine'))
            pick(N,K,mode,('baseline','frame_canonical'))
        selected=list(dict.fromkeys(selected+list(range(len(pre)))))[:32]
        d['resource_feasible_not_submitted']=[r for i,r in enumerate(pre) if i not in selected]
        pre=[pre[i] for i in selected];cs=[cs[i] for i in selected];d['preflight']=pre
        d['circuit_sha256']={p.name:sha256(p) for p in OUT.glob('*.qpy')};save(d)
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
                x=decode_word(int(bit,2),s['width'],s['decoder']);decoded[format(x,f"0{s['data_qubits']}b")]+=v
            assert sum(decoded.values())==total and len(decoded)==len(raw)
            hits=sum(v for bit,v in decoded.items() if math.prod(decode(int(bit,2),s['width']))==s['N'])
            mod_hits=sum(v for bit,v in decoded.items() if (math.prod(decode(int(bit,2),s['width']))-s['N'])%(1<<s['modulus_width'])==0)
            p=hits/total;dur=s['estimated_duration_seconds']
            out.append(dict(s,raw_counts=raw,decoded_counts=dict(decoded),shots=total,correct_pair_count=hits,unconditional_success=p,
                modular_success=mod_hits/total,modular_false_positive_probability=(mod_hits-hits)/total,
                expected_shots_to_success=1/p if p else None,expected_native_twoq_per_success=s['native_twoq']/p if p else None,
                estimated_duration_per_success_seconds=dur/p if p and dur is not None else None))
        d['results']=out;d['status']='MEASURED_REAL_QPU';save(d);print(json.dumps(d,default=str),flush=True);return 0
    except Exception as e:
        d.update(status='STOPPED_NO_RETRY',reason=type(e).__name__+': '+str(e)[:400]);save(d)
        print(json.dumps(d,default=str),flush=True);return 1
if __name__=='__main__':raise SystemExit(main())
