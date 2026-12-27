"""Independent, preregistered N=5293 real-hardware replication.

Two separately submitted Open Plan jobs, same frozen synthesis seeds and
schedules, matched one_pi and no-amplification controls, plus on-chip
canonicalization of the complete encoded readout. No factor-based decoding.
"""
import json,os,math,cmath
from pathlib import Path
from datetime import datetime,timezone
from collections import Counter
from qiskit import QuantumCircuit,ClassicalRegister,qpy
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission
from qrr_hardware_provenance import snapshot,attach,sha256
from qrr_cci_topology_carry_reuse import decode,native_stats
import qrr_cci_gsc_gray_cabr as gray
import qrr_cci_gsc_carried_frame as frame
import qrr_cci_gsc_terminal_boundary as terminal
N=5293;W=7;K=14;M=W-2;DATA=2*W-3
MODE='harmonic5_1';ARM='gray_terminal_relative'
SYNTH_SEED=771;VARIANT=2;REPLAY_SEED=89
SHOTS=1024;MAX_JOBS=2;CAP=frame.CAP;TWO_CAP=frame.TWO_CAP;DEPTH_CAP=frame.DEPTH_CAP
OUT=Path('results/real_qpu/cci_gsc_5293_replication')
PREVIOUS=Path('results/real_qpu/cci_gsc_gray_cabr/receipt_52028596405.json')
def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')

def append_decoder(c,meta,method):
    """Implement the entire inverse affine coordinate map as X/CX gates.
    No factor data/number N is used. Valid on every possible raw word.
    Monomial gates after terminal relative phases preserve measurement.
    """
    z=c.copy()
    if method=='separate':
        frame.restore_candidate(z,meta['candidate_rows'],None)
        for j,(a,b) in enumerate(zip(meta['affine_linear'],meta['affine_constant'])):
            if b:z.x(M+j)
            for i in frame.bits(a):z.cx(i,M+j)
        for a,b in reversed(meta['output_rowops']):z.cx(M+a,M+b)
    elif method=='fused':
        offset=frame.encode_word(0,W,meta)
        cols=[frame.encode_word(1<<i,W,meta)^offset for i in range(DATA)]
        rows=frame.transpose_rows(cols)
        for i in frame.bits(offset):z.x(i)
        frame.restore_candidate(z,rows,None)
    else:raise ValueError(method)
    return z

def check_decoder(meta):
    checks=0
    for method in ('separate','fused'):
        c=append_decoder(QuantumCircuit(DATA),meta,method)
        for raw in range(1<<DATA):
            got=frame.sparse(c,raw);expected=frame.decode_word(raw,W,meta)
            assert set(got)=={expected} and abs(got[expected]-1)<1e-8,(method,raw)
            checks+=1
    return checks

def zero_control(meta):
    # Recover the exact terminal candidate frame by executing the specified
    # compiler, NOT by inspecting solution labels or factor probabilities.
    n=DATA;rows=frame.identity(M)
    for t,beta in frame.base.SCHEDULES[MODE]:
        _,rows=gray.phase_gray(N,W,K,t,rows,n,None,SYNTH_SEED,VARIANT)
        rows=frame.hadamard_frame(rows)
        _,rows=gray.reflect_gray(M,beta,rows,n,None,SYNTH_SEED,VARIANT)
        rows=frame.hadamard_frame(rows)
    mat,md=frame.factored_material(N,W,rows,None,True,SYNTH_SEED)
    mat=terminal.terminal_lower(mat);md['terminal_relative_phase']=True
    assert md==meta,(md,meta)
    c=QuantumCircuit(max(DATA,mat.num_qubits));c.h(range(M))
    c.compose(mat,qubits=range(mat.num_qubits),inplace=True)
    return c

def full_material_canonical():
    # Alternative canonical lowering directly materializes all quotient bits
    # in the carried candidate basis before on-chip affine cleanup.
    c=QuantumCircuit(DATA);c.h(range(M));rows=frame.identity(M)
    for t,beta in frame.base.SCHEDULES[MODE]:
        q,rows=gray.phase_gray(N,W,K,t,rows,DATA,None,SYNTH_SEED,VARIANT);c.compose(q,inplace=True)
        c.h(range(M));rows=frame.hadamard_frame(rows)
        q,rows=gray.reflect_gray(M,beta,rows,DATA,None,SYNTH_SEED,VARIANT);c.compose(q,inplace=True)
        c.h(range(M));rows=frame.hadamard_frame(rows)
    mat,md=frame.factored_material(N,W,rows,None,False,SYNTH_SEED)
    mat=terminal.terminal_lower(mat)
    if mat.num_qubits>c.num_qubits:
        z=QuantumCircuit(mat.num_qubits);z.compose(c,qubits=range(c.num_qubits),inplace=True);c=z
    c.compose(mat,qubits=range(mat.num_qubits),inplace=True)
    return c,md

def build_all():
    c,meta,tr=gray.build(N,W,K,MODE,ARM,None,SYNTH_SEED,VARIANT)
    p,pm,pt=gray.build(N,W,K,'one_pi',ARM,None,SYNTH_SEED,VARIANT)
    z=zero_control(meta)
    canonical=frame.canonical_decoder(W);canonical['terminal_relative_phase']=True
    cases=[('gray_replay',MODE,c,meta,'encoded'),
           ('matched_pi','one_pi',p,pm,'encoded'),
           ('conditioned_no_amplification','zero',z,meta,'encoded')]
    for method in ('separate','fused'):
        cases.append(('gray_canonical',MODE,append_decoder(c,meta,method),canonical,method))
        cases.append(('conditioned_canonical','zero',append_decoder(z,meta,method),canonical,method))
    full,fullmeta=full_material_canonical()
    for method in ('separate','fused'):
        cases.append(('gray_canonical',MODE,append_decoder(full,fullmeta,method),canonical,'full_material_'+method))
    out=[]
    for name,mode,q,md,method in cases:
        s=terminal.validate(q,N,W,K,mode,'terminal_relative',md)
        s.update(name=name,mode=mode,decoder_method=method,canonical_physical_readout=method!='encoded')
        assert s['ideal_modular_false_positive_probability']<1e-10
        out.append((q,s))
    checks=check_decoder(meta)+check_decoder(fullmeta)
    return out,checks

def score(raw,s):
    """Aggregate every measured word. For physical canonical output the
    independently implemented classical decoder is identity.
    No modular arithmetic used to obtain either candidate factor.
    """
    total=sum(raw.values());decoded=Counter();pairs=Counter()
    for bit,v in raw.items():
        word=int(bit,2)
        if s['canonical_physical_readout']:x=word
        else:x=frame.decode_word(word,W,s['decoder'])
        decoded[format(x,f'0{DATA}b')]+=v
        # Independent arithmetic interpretation of the measured bits.
        p=(1<<(W-1))+1+2*(x&((1<<M)-1));q=1+2*(x>>M)
        assert (p,q)==tuple(decode(x,W))
        pairs[f'{p}x{q}']+=v
    assert sum(decoded.values())==total and len(decoded)==len(raw)
    hits={a:v for a,v in pairs.items() if math.prod(map(int,a.split('x')))==N}
    count=sum(hits.values())
    aliases=sum(v for a,v in pairs.items() if (math.prod(map(int,a.split('x')))-N)%(1<<K)==0)-count
    return dict(raw_counts=raw,decoded_counts=dict(decoded),correct_factor_pair_counts=hits,shots=total,
                correct_pair_count=count,unconditional_success=count/total,
                modular_false_positive_count=aliases,modular_false_positive_probability=aliases/total,
                all_outcomes_retained=True)

def main():
    d=dict(experiment='CCI_GSC_5293_independent_replication',research_lead='Chase Lunsford / CaMaLabs',
           utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
           status='PREFLIGHT_PENDING',N=N,width=W,modulus_width=K,paid_runtime_authorized=False,
           simulator_fallback=False,no_postselection=True,shots_per_circuit=SHOTS,max_jobs=MAX_JOBS,
           max_execution_time_seconds_per_job=CAP,native_twoq_cap=TWO_CAP,native_depth_cap=DEPTH_CAP,
           previous_receipt=str(PREVIOUS),fixed_synthesis=dict(arm=ARM,seed=SYNTH_SEED,variant=VARIANT,replay_transpile_seed=REPLAY_SEED),
           jobs=[])
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return 1
    try:
        out,checks=build_all();d['ideal']=[s for _,s in out];d['all_word_quantum_decoder_checks']=checks
        prev=json.loads(PREVIOUS.read_text());old=next(x for x in prev['results'] if x['N']==N and x['modulus_width']==K and x['mode']==MODE and x['arm']==ARM)
        assert out[0][1]['decoder']==old['decoder'],'Frozen replay decoder differs'
        assert out[0][1]['logical_ops']==old['logical_ops'],'Frozen replay gate counts differ'
        historical=score(old['raw_counts'],out[0][1])
        assert historical['correct_pair_count']==old['correct_pair_count']
        d['historical_raw_count_recheck']={k:v for k,v in historical.items() if k not in ('raw_counts','decoded_counts')}
        save(d);print(json.dumps(dict(validation='PASS',historical=d['historical_raw_count_recheck'],
            all_word_quantum_decoder_checks=checks)),flush=True)
        token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
        if not token:raise RuntimeError('Missing IBM credential')
        opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
        if os.getenv('IBM_QUANTUM_INSTANCE','').strip():opts['instance']=os.getenv('IBM_QUANTUM_INSTANCE').strip()
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service)
        b=service.backend('ibm_fez')
        if b.configuration().simulator is not False or not b.status().operational:raise RuntimeError('Fez unavailable')
        assert_open_plan_submission(service,b);prov=snapshot(b,OUT,'preflight');d['calibration_preflight']=prov
        audit=[];groups={}
        for c,s in out:
            z=c.copy();cr=ClassicalRegister(DATA,'meas');z.add_register(cr);z.measure(range(DATA),cr)
            # Fixed historical replay seed first. For controls/direct-output
            # circuit, optimization is by native resources, never by results.
            seeds=(REPLAY_SEED,) if s['name'] in ('gray_replay','matched_pi') else (89,117,2075,13,41,173,313,677,771,1009,2027,4099)
            for seed in seeds:
                pm=generate_preset_pass_manager(backend=b,optimization_level=3,seed_transpiler=seed,routing_method='sabre')
                isa=attach(pm.run(z),prov);two,depth,used=native_stats(isa)
                try:dur=float(isa.estimate_duration(b.target,unit='s'))
                except Exception:dur=None
                row=dict(s,seed=seed,native_twoq=two,native_depth=depth,physical_qubits=used,estimated_duration_seconds=dur)
                audit.append({k:v for k,v in row.items() if k!='decoder'});groups.setdefault(s['name'],[]).append((row,z,isa))
        pre=[];cs=[];skipped=[]
        for name,items in groups.items():
            row,z,isa=min(items,key=lambda a:(a[0]['native_twoq']>TWO_CAP or a[0]['native_depth']>DEPTH_CAP,
                     a[0]['native_twoq'],a[0]['native_depth'],a[0]['estimated_duration_seconds'] or math.inf))
            for label,qc in [('logical',z),('native',isa)]:
                with (OUT/f'{name}_{label}.qpy').open('wb') as f:qpy.dump(qc,f)
            if row['native_twoq']>TWO_CAP or row['native_depth']>DEPTH_CAP:skipped.append(dict(row,reason='Common native caps'))
            else:pre.append(row);cs.append(isa)
        d.update(preflight=pre,preflight_audit=audit,skipped=skipped,circuit_sha256={p.name:sha256(p) for p in OUT.glob('*.qpy')});save(d)
        if not cs or not any(s['name']=='gray_replay' for s in pre):
            d['status']='PREFLIGHT_ONLY_NO_REPLAY';save(d);print(json.dumps(d,default=str),flush=True);return 0
        sampler=SamplerV2(mode=b,options={'max_execution_time':CAP,'dynamical_decoupling':{'enable':False},'twirling':{'enable_gates':False,'enable_measure':False}})
        for j in range(MAX_JOBS):
            prov=snapshot(b,OUT,f'replicate_{j+1}')
            actual=[attach(c.copy(),prov) for c in cs]
            record=dict(replicate=j+1,calibration=prov,submitted_utc=datetime.now(timezone.utc).isoformat(),status='SUBMISSION_ATTEMPT')
            d['jobs'].append(record);d['status']='SUBMISSION_ATTEMPT';save(d)
            assert assert_open_plan_submission(service,b)['open_plan_verified']
            job=sampler.run(actual,shots=SHOTS);record['job_id']=job.job_id();save(d)
            print(json.dumps(dict(replicate=j+1,job_id=job.job_id())),flush=True)
            result=job.result(timeout=600);assert len(result)==len(pre)
            record['results']=[dict(s,**score(pub.data.meas.get_counts(),s)) for pub,s in zip(result,pre)]
            record['status']='MEASURED_REAL_QPU';record['completed_utc']=datetime.now(timezone.utc).isoformat();save(d)
        d['status']='MEASURED_REAL_QPU';save(d);print(json.dumps(d,default=str),flush=True);return 0
    except Exception as e:
        import traceback
        traceback.print_exc()
        d.update(status='STOPPED_NO_RETRY',reason=type(e).__name__+': '+str(e)[:400]);save(d)
        print(json.dumps(d,default=str),flush=True);return 1
if __name__=='__main__':raise SystemExit(main())
