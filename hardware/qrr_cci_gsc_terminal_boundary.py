"""CCI-T/GSC reusable-width template and terminal nonlinear boundary lowering.

The hardware optimization is valid only at terminal computational readout.
Relative-phase gates must not replace coherent arithmetic in the oracle.
The width-only template retains public N as input wires, not compiler constants.
"""
import math, os, json, random, time, cmath
from collections import Counter
from pathlib import Path
from datetime import datetime, timezone
from functools import lru_cache
from qiskit import QuantumCircuit, ClassicalRegister, qpy
from qiskit.circuit.library import RCCXGate
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService, SamplerV2
from ibm_runtime_guard import assert_open_plan_submission
from qrr_hardware_provenance import snapshot, attach, sha256
from qrr_cci_topology_carry_reuse import decode, native_stats
import qrr_cci_gsc_carried_frame as frame
import qrr_cci_gsc_cabr_stitched as prior
topo=frame.topo
base=frame.base
OUT=Path('results/real_qpu/cci_gsc_terminal_boundary')
SHOTS=512
CAP=frame.CAP
TWO_CAP=frame.TWO_CAP
DEPTH_CAP=frame.DEPTH_CAP
# Prespecified public-width schedules. No factor-informed phase fitting.
SPECS=[
    (1591,6,11,'harmonic5_1'), (1591,6,12,'harmonic5_1'),
    (5293,7,8,'one_pi'), (5293,7,14,'one_pi'),
    (5293,7,14,'harmonic5_1'), (5293,7,14,'one_halfpi'),
    (17947,8,8,'zero'), (17947,8,16,'harmonic5_1'),
    (143,4,8,'dyadic_echo'), (209,5,9,'one_halfpi'),
    (1517,6,12,'harmonic5_1')
]
ARMS=('prior_factored_affine','terminal_relative','chain_exact','chain_terminal_relative')
def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')

def zero_phase_chain(c, controls, scratch, beta):
    """Exact zero-state reflection using clean borrowed output wires.
    Relative compute/inverse pairs cancel *all* phases before the next H.
    The zero projector is invariant under any invertible parity frame.
    """
    m=len(controls); c.x(controls)
    if m==1:c.p(beta,controls[0])
    elif m==2:c.cp(beta,*controls)
    else:
        triples=[]
        for j in range(m-2):
            q=[controls[0] if j==0 else scratch[j-1],controls[j+1],scratch[j]]
            c.append(RCCXGate(),q);triples.append(q)
        c.cp(beta,scratch[m-3],controls[-1])
        for q in reversed(triples):c.append(RCCXGate().inverse(),q)
    c.x(controls)

def chain_amplify(N,w,K,mode,patch=None,seed=0):
    m=w-2;n=2*w-3;c=QuantumCircuit(n);rows=frame.identity(m);c.h(range(m));trace=[]
    for t,beta in base.SCHEDULES[mode]:
        q,rows=frame.carried_phase(N,w,K,t,rows,n,patch,seed);c.compose(q,inplace=True)
        trace.append(dict(stage='oracle',rows=rows[:],cx=q.count_ops().get('cx',0)))
        c.h(range(m));rows=frame.hadamard_frame(rows)
        zero_phase_chain(c,list(range(m)),list(range(m,n)),beta)
        trace.append(dict(stage='exact_chain_reflection',rows=rows[:],scratch=max(m-2,0)))
        c.h(range(m));rows=frame.hadamard_frame(rows)
    return c,rows,trace

def terminal_lower(mat):
    """Every operation here is monomial. Restrict relative phase lowering to
    final materialization; preserve basis permutation for arbitrary inputs.
    For large controls borrow fresh clean scratch and uncompute it exactly.
    """
    ops=[];maxscratch=0
    for ins in mat.data:
        name=ins.operation.name
        q=[mat.find_bit(v).index for v in ins.qubits]
        controls=len(q)-1 if name in ('ccx','mcx') else 0
        maxscratch=max(maxscratch,max(0,controls-2));ops.append((ins,name,q))
        assert name in ('x','cx','ccx','mcx','rccx','rccx_dg','rccx_inv'), name
    c=QuantumCircuit(mat.num_qubits+maxscratch);c.global_phase=mat.global_phase
    for ins,name,q in ops:
        if name in ('ccx','mcx') and len(q)>=3:
            ctr=q[:-1];target=q[-1];tmp=list(range(mat.num_qubits,c.num_qubits));triples=[]
            for j in range(len(ctr)-2):
                qs=[ctr[0] if j==0 else tmp[j-1],ctr[j+1],tmp[j]]
                c.append(RCCXGate(),qs);triples.append(qs)
            c.append(RCCXGate(),[ctr[0] if len(ctr)==2 else tmp[len(ctr)-3],ctr[-1],target])
            for qs in reversed(triples):c.append(RCCXGate().inverse(),qs)
        else:c.append(ins.operation,q)
    return c

def make(N,w,K,mode,arm,patch=None,seed=0):
    if arm=='prior_factored_affine':
        return frame.make(N,w,K,mode,'frame_factored_affine',patch,seed)
    a=chain_amplify if arm.startswith('chain') else frame.frame_amplify
    c,rows,trace=a(N,w,K,mode,patch,seed)
    mat,meta=frame.factored_material(N,w,rows,patch,True,seed)
    rel=arm.endswith('relative')
    if rel:mat=terminal_lower(mat)
    meta['terminal_relative_phase']=rel
    if mat.num_qubits>c.num_qubits:
        z=QuantumCircuit(mat.num_qubits);z.compose(c,qubits=range(c.num_qubits),inplace=True);c=z
    c.compose(mat,qubits=range(mat.num_qubits),inplace=True)
    return c,meta,trace

def validate(c,N,w,K,mode,arm,meta):
    if not arm.endswith('relative'):return frame.validate(c,N,w,K,mode,arm,meta)
    labels,ref=topo.reference(N,w,K,mode);n=2*w-3
    v=frame.sparse(c); assert all(x<1<<n for x in v),'dirty workspace'
    got={frame.decode_word(x,w,meta):z for x,z in v.items()}
    err=max(abs(abs(got.get(x,0))**2-abs(ref.get(x,0))**2) for x in set(got)|set(ref))
    assert err<1e-8,(N,K,mode,arm,err)
    # Standalone terminal basis-permutation validation is in local_validation.
    p=sum(abs(got.get(x,0))**2 for x,r in labels.items() if r==0)
    mp=sum(abs(got.get(x,0))**2 for x,r in labels.items() if r%(1<<K)==0)
    return dict(N=N,width=w,arm=arm,mode=mode,modulus_width=K,prefix_bits=K-w,
        phase_profile='bilinear',ideal_success=p,ideal_modular_success=mp,
        ideal_modular_false_positive_probability=max(0,mp-p),data_qubits=n,workspace_qubits=c.num_qubits-n,
        baseline_factor_probability=sum(r==0 for r in labels.values())/len(labels),
        logical_ops=dict(c.count_ops()),logical_depth=c.depth(),probability_validation_max_error=err,
        terminal_relative_phase=True,decoder=meta)

@lru_cache(None)
def generic_graph(w,block=2):
    """Same carry graph for every odd N of a given width.
    Inputs: candidate inner bits, then bits N[1:2w]. No N constants.
    """
    m=w-2;ni=2*w-1;g=prior.CarryGraph(m+ni)
    p=[1]+list(range(2,m+2))+[1];Nbits=[1]+list(range(m+2,m+ni+2))
    q=[1];carry=[0]*(w.bit_length()+1);seams=[]
    for start in range(1,w,block):
        incoming=tuple(carry)
        for k in range(start,min(w,start+block)):
            s=carry[:]
            for i in range(1,k+1):s=g.add_bit(s,g.and_(p[i],q[k-i]))
            q.append(g.xor(s[0],Nbits[k]))
            # If N[k]=0 and s[0]=1, adding the chosen quotient bit
            # produces a carry. This is now a coherent input-controlled bit.
            carry=g.add_bit(s[1:]+[0],g.and_(s[0],g.xor(1,Nbits[k])))
        g.frozen.update(q);g.frozen.update(carry)
        seams.append((incoming,tuple(carry)))
    return g,p,q,Nbits,seams

def generic_template(w,block=2,K=None,t=1):
    """Width-only reusable exact quotient and product-phase templates.
    Input N is prepared externally. No arithmetic gates depend on N.
    The two circuits leave all scratch clean; phase is a coherent diagonal.
    """
    K=2*w if K is None else K
    g,p,q,nb,seams=generic_graph(w,block);m=w-2;d=g.m;mod=1<<K
    u,ref=prior.compute_graph(g,q[1:],d+w-1);material=u.copy()
    for j,a in enumerate(q[1:]):
        if a==1:material.x(d+j)
        elif a:material.cx(ref[a],d+j)
    material.compose(u.inverse(),inplace=True)
    coeff=Counter()
    for i,a in enumerate(p):
        for j,b in enumerate(q):
            if a and b:coeff[tuple(sorted(set((a,b))-{1}))]+=1<<(i+j)
    for j,b in enumerate(nb):coeff[() if b==1 else (b,)]-=1<<j
    coeff={k:t*v%mod for k,v in coeff.items() if t*v%mod}
    roots={a for key in coeff for a in key}
    u,ref=prior.compute_graph(g,roots,d);phase=u.copy()
    for key,v in coeff.items():frame.rec.emit_phase(phase,[ref[a] for a in key],math.tau*v/mod)
    phase.compose(u.inverse(),inplace=True)
    return material,phase

def width_probe():
    rng=random.Random(81032);report=[]
    for w in (4,6,8,12,16,24,32):
        m=w-2;g,p,q,nb,seams=generic_graph(w,2)
        tests=0
        Ns=[(1<<(2*w-2))|1,(1<<(2*w-1))|3,((1<<(2*w))-1)]
        if w==4:Ns += [91,143]
        if w==6:Ns += [1517,1591]
        for N in Ns:
            xs=range(1<<m) if m<=6 else [rng.randrange(1<<m) for _ in range(64)]
            for x in xs:
                inp=x|((N>>1)<<m);pp=(1<<(w-1))+1+2*x
                qq=sum(v<<i for i,v in enumerate(g.evaluate(q,inp)))
                assert qq==N*pow(pp,-1,1<<w)%(1<<w),(w,N,x,qq)
                tests+=1
        row=dict(width=w,input_N_bits=2*w-1,candidate_bits=m,graph_nodes=len(g.reachable(q)),seams=len(seams),arithmetic_basis_checks=tests)
        # Build one identical circuit for every same-width N; verify the
        # actual reversible gates at small widths with independent arithmetic.
        if w<=8:
            mat,phase=generic_template(w)
            gatechecks=0
            for N in Ns:
                for x in (range(1<<m) if w<=6 else [0,1,(1<<m)-1]):
                    inp=x|((N>>1)<<m);pp=(1<<(w-1))+1+2*x;qq=N*pow(pp,-1,1<<w)%(1<<w)
                    got=frame.sparse(mat,inp);target=inp|((qq>>1)<<g.m)
                    assert set(got)=={target} and abs(got[target]-1)<1e-8,(w,N,x,'material')
                    got=frame.sparse(phase,inp);want=cmath.exp(1j*math.tau*((pp*qq-N)%(1<<(2*w)))/(1<<(2*w)))
                    assert set(got)=={inp} and abs(got[inp]-want)<1e-8,(w,N,x,'phase')
                    gatechecks+=1
            row.update(gate_basis_checks=gatechecks,material_qubits=mat.num_qubits,material_ops=dict(mat.count_ops()),
                       phase_qubits=phase.num_qubits,phase_ops=dict(phase.count_ops()))
        report.append(row)
    return report

def local_validation():
    out=[];bijections=0;basis_checks=0
    # Verify exact reflection on all candidate basis states independently of N.
    for m in range(1,9):
        for beta in (math.pi,math.pi/2,-math.pi/2):
            c=QuantumCircuit(m+max(0,m-2))
            zero_phase_chain(c,list(range(m)),list(range(m,c.num_qubits)),beta)
            for x in range(1<<m):
                got=frame.sparse(c,x)
                want=cmath.exp(1j*beta) if x==0 else 1
                assert set(got)=={x} and abs(got[x]-want)<1e-8,(m,beta,x,'reflection')
    for N,w,K,mode in SPECS:
        m=w-2;n=2*w-3
        for arm in ARMS:
            c,meta,trace=make(N,w,K,mode,arm);r=validate(c,N,w,K,mode,arm,meta);r['frame_trace']=trace
            for x in range(1<<n):
                assert frame.decode_word(frame.encode_word(x,w,meta),w,meta)==x
                assert frame.encode_word(frame.decode_word(x,w,meta),w,meta)==x
                bijections+=1
            if arm.endswith('relative'):
                a=chain_amplify if arm.startswith('chain') else frame.frame_amplify
                _,rows,_=a(N,w,K,mode)
                mat,md=frame.factored_material(N,w,rows,None,True,0)
                lower=terminal_lower(mat)
                for x in range(1<<m):
                    y=frame.apply_rows(rows,x)
                    u=frame.sparse(mat,y);v=frame.sparse(lower,y)
                    pp=(1<<(w-1))+1+2*x;qq=N*pow(pp,-1,1<<w)%(1<<w)
                    assert set(u)==set(v) and len(v)==1
                    raw=next(iter(v));assert frame.decode_word(raw,w,md)==x|((qq>>1)<<m)
                    assert raw<1<<n and abs(abs(v[raw])-1)<1e-8
                    basis_checks+=1
            out.append(r)
    return out,bijections,basis_checks

def main():
    d=dict(experiment='CCI_GSC_terminal_boundary',research_lead='Chase Lunsford / CaMaLabs',
           utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
           status='PREFLIGHT_PENDING',paid_runtime_authorized=False,simulator_fallback=False,no_postselection=True,
           max_jobs=1,shots_per_circuit=SHOTS,native_twoq_cap=TWO_CAP,native_depth_cap=DEPTH_CAP,
           previous_receipt='results/real_qpu/cci_gsc_carried_frame/receipt_52023629015.json')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return 1
    try:
        d['width_template']=width_probe()
        d['ideal'],d['decoder_bijection_checks'],d['terminal_basis_checks']=local_validation();save(d)
        print(json.dumps(dict(validation='PASS',width_template=d['width_template'],terminal_basis_checks=d['terminal_basis_checks'])),flush=True)
        token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
        if not token:raise RuntimeError('Missing IBM credential')
        opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
        if os.getenv('IBM_QUANTUM_INSTANCE','').strip():opts['instance']=os.getenv('IBM_QUANTUM_INSTANCE').strip()
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service)
        b=service.backend('ibm_fez')
        if b.configuration().simulator is not False or not b.status().operational:raise RuntimeError('Fez unavailable')
        assert_open_plan_submission(service,b);prov=snapshot(b,OUT,'benchmark');d['calibration']=prov
        pre=[];cs=[];skipped=[];audit=[]
        for N,w,K,mode in SPECS:
            n=2*w-3
            for arm in ARMS:
                c,meta,trace=make(N,w,K,mode,arm);s=validate(c,N,w,K,mode,arm,meta)
                z=c.copy();cr=ClassicalRegister(n,'meas');z.add_register(cr);z.measure(range(n),cr)
                name=f'N{N}_{arm}_K{K}_{mode}';items=[]
                for seed in (2075,117,89):
                    pm=generate_preset_pass_manager(backend=b,optimization_level=3,seed_transpiler=seed,routing_method='sabre')
                    isa=attach(pm.run(z),prov);two,depth,used=native_stats(isa)
                    try:dur=float(isa.estimate_duration(b.target,unit='s'))
                    except Exception:dur=None
                    row=dict(s,name=name,seed=seed,native_twoq=two,native_depth=depth,physical_qubits=used,
                             estimated_duration_seconds=dur,frame_trace=trace)
                    audit.append({k:v for k,v in row.items() if k not in ('decoder','frame_trace')});items.append((row,isa))
                row,isa=min(items,key=lambda a:(a[0]['native_twoq']>TWO_CAP or a[0]['native_depth']>DEPTH_CAP,a[0]['native_twoq'],a[0]['native_depth']))
                for label,qc in [('logical',z),('native',isa)]:
                    with (OUT/f"{name}_{label}.qpy").open('wb') as f:qpy.dump(qc,f)
                if row['native_twoq']>TWO_CAP or row['native_depth']>DEPTH_CAP:skipped.append(dict(row,reason='Common native resource cap'))
                else:pre.append(row);cs.append(isa)
            d.update(preflight_audit=audit,feasible_candidates=pre,skipped=skipped);save(d)
        # Preserve matched controls in each priority group; reserve places
        # for the small numbers rather than fill the job with one N.
        selected=[]
        for N,K,mode in [(1591,11,'harmonic5_1'),(5293,14,'harmonic5_1'),(5293,8,'one_pi'),
                         (17947,8,'zero'),(17947,16,'harmonic5_1'),(209,9,'one_halfpi'),
                         (143,8,'dyadic_echo'),(1517,12,'harmonic5_1'),
                         (5293,14,'one_pi'),(5293,14,'one_halfpi'),(1591,12,'harmonic5_1')]:
            group=[i for i,r in enumerate(pre) if (r['N'],r['modulus_width'],r['mode'])==(N,K,mode)]
            if len(selected)+len(group)<=28:selected.extend(group)
        rep=next((i for i in selected if pre[i]['N']==1591 and pre[i]['modulus_width']==11 and pre[i]['arm']=='prior_factored_affine'),None)
        if rep is not None:selected.append(rep)
        d['resource_feasible_not_submitted']=[r for i,r in enumerate(pre) if i not in selected]
        pre=[dict(pre[i],replicate=j==len(selected)-1 and rep is not None) for j,i in enumerate(selected)];cs=[cs[i] for i in selected]
        d['preflight']=pre;d['circuit_sha256']={p.name:sha256(p) for p in OUT.glob('*.qpy')};save(d)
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
        traceback.print_exc()
        d.update(status='STOPPED_NO_RETRY',reason=type(e).__name__+': '+str(e)[:400]);save(d)
        print(json.dumps(d,default=str),flush=True);return 1

if __name__=='__main__':raise SystemExit(main())
