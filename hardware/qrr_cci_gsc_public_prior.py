"""CCI/GSC public input interval + wheel state conditioning without amplification.
Factor values never enter preparation or quotient compilation. Balanced prior
explicitly assumes both factors have width w; broad controls retain original domain.
Calibration-aware preflight and same-job local readout/Ramsey witnesses.
"""
import math,os,json
from pathlib import Path
from datetime import datetime,timezone
from collections import Counter
from functools import lru_cache
from qiskit import QuantumCircuit,ClassicalRegister,qpy
from qiskit.circuit.library import RYGate
from qiskit.quantum_info import Statevector
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission
from qrr_hardware_provenance import snapshot,attach,sha256
from qrr_cci_topology_carry_reuse import decode,native_stats
import qrr_cci_gsc_carried_frame as frame
import qrr_cci_gsc_terminal_boundary as terminal
rec=frame.rec;topo=frame.topo
OUT=Path('results/real_qpu/cci_gsc_public_prior')
SHOTS=512;CAP=frame.CAP;TWO_CAP=frame.TWO_CAP;DEPTH_CAP=frame.DEPTH_CAP
# Fixed public test numbers and widths; no phase tuning or solution-driven selection.
SPECS=[(5293,7),(17947,8),(1591,6),(8051,7),(209,5)]
PRIORS=('broad','broad_wheel','balanced','balanced_wheel')
WHEEL=(3,5,7)
def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')

class PublicPrior:
    def __init__(self,N,w,kind):
        self.N=N;self.w=w;self.m=w-2;self.p0=(1<<(w-1))+1;self.kind=kind
        self.lo=0;self.hi=(1<<self.m)-1
        if kind.startswith('balanced'):
            pl=max(self.p0,(N+((1<<w)-2))//((1<<w)-1))
            pu=min((1<<w)-1,N//(1<<(w-1)))
            self.lo=max(0,(pl-self.p0+1)//2);self.hi=min(self.hi,(pu-self.p0)//2)
        self.primes=tuple(p for p in WHEEL if kind.endswith('wheel') and N%p!=0)
        self.period=math.prod(self.primes)
        self.residues=tuple(x for x in range(self.period) if all((self.p0+2*x)%p for p in self.primes))
    @lru_cache(None)
    def count(self,lo,hi):
        lo=max(lo,self.lo);hi=min(hi,self.hi)
        if lo>hi:return 0
        return sum((hi-r)//self.period-(lo-1-r)//self.period for r in self.residues)
    def prefix(self,bits,prefix):
        rem=self.m-bits
        return self.count(prefix<<rem,((prefix+1)<<rem)-1)
    @property
    def size(self):return self.prefix(0,0)
    def fixed(self):
        # Bounded-width public mask analysis only. No q(x) evaluation.
        # Counting periodic intervals, not building factor predicates.
        zero=one=0
        for b in range(self.m):
            half=1<<b;num=sum(self.count(i+half,i+2*half-1) for i in range(0,1<<self.m,2*half))
            if num==0:zero|=half
            elif num==self.size:one|=half
        return zero,one
    def supports(self,x):
        return self.lo<=x<=self.hi and x%self.period in self.residues
    def info(self):
        zero,one=self.fixed()
        return dict(prior=self.kind,candidate_count=self.size,p_min=self.p0+2*self.lo,p_max=self.p0+2*self.hi,
                    balanced_width_assumption=self.kind.startswith('balanced'),excluded_small_primes=list(self.primes),
                    residue_period=self.period,fixed_zero_mask=zero,fixed_one_mask=one)

def prepare(prior):
    """Exact positive uniform state via prefix counts of public residue classes.
    Controlled rotations only for branches whose counts differ. Bounded test
    compilation, not a claim of polynomial global state-preparation cost.
    """
    assert prior.size>0
    m=prior.m;c=QuantumCircuit(m);zero,one=prior.fixed();fixed=zero|one
    def walk(depth,word,controls,values):
        if depth==m:return
        bit=m-depth-1;left=prior.prefix(depth+1,word*2);right=prior.prefix(depth+1,word*2+1)
        if not left+right:return
        # A complete subtree on remaining unfixed bits is a uniform product,
        # not an exponentially large conditional-rotation tree.
        free=[i for i in range(bit+1) if not fixed>>i&1]
        if left+right==1<<len(free):
            neg=[i for i,v in zip(controls,values) if not v]
            if neg:c.x(neg)
            for i in free:
                if not controls:c.h(i)
                else:c.append(RYGate(math.pi/2).control(len(controls)),controls+[i])
            if neg:c.x(neg)
            return
        if fixed>>bit&1:
            if one>>bit&1:
                # Global fixed bits may be X'ed once outside recursion.
                assert not left;walk(depth+1,word*2+1,controls,values)
            else:assert not right;walk(depth+1,word*2,controls,values)
            return
        angle=2*math.asin(math.sqrt(right/(left+right)))
        if angle>1e-12:
            neg=[i for i,v in zip(controls,values) if not v]
            if neg:c.x(neg)
            if not controls:
                if not left:c.x(bit)
                elif left==right:c.h(bit)
                else:c.ry(angle,bit)
            elif not left:
                if len(controls)==1:c.cx(controls[0],bit)
                else:c.mcx(controls,bit)
            else:c.append(RYGate(angle).control(len(controls)),controls+[bit])
            if neg:c.x(neg)
        # Every nonfixed previous bit is a distinguishing control, including
        # those which are deterministic only within a particular prefix.
        if left:walk(depth+1,word*2,controls+[bit],values+[0])
        if right:walk(depth+1,word*2+1,controls+[bit],values+[1])
    if one:c.x(frame.bits(one))
    walk(0,0,[],[])
    return c

def simplify_polys(polys,zero,one):
    out=[]
    for a in polys:
        p=set()
        for k in a:
            if not k&zero:p.symmetric_difference_update((k&~one,))
        out.append(frozenset(p))
    return out

def compile_case(N,w,kind,readout,patch=None):
    p=PublicPrior(N,w,kind)
    if not p.size:return None
    m=w-2;n=2*w-3;prep=prepare(p);zero,one=p.fixed()
    orig=rec.bounded_anf(N,w,0)[1:]
    ds=simplify_polys(orig,zero,one)
    if readout=='canonical':
        ops=[];constant=[0]*(w-1);linear=[0]*(w-1);retained=ds
    else:
        ds,ops=frame.output_reduce(ds,True,'reduce')
        constant=[int(0 in d) for d in ds];linear=[sum(k for k in d if k.bit_count()==1) for d in ds]
        retained=[frozenset(k for k in d if k.bit_count()>1) for d in ds]
    items=[(a,j) for j,d in enumerate(retained) for a in sorted(d)]
    _,left,groups=rec.factor_items(items,m,False,True)
    mat=rec.synth_items(m,n,0,left,groups,False);mat=terminal.terminal_lower(mat)
    c=QuantumCircuit(max(n,mat.num_qubits));c.compose(prep,qubits=range(m),inplace=True)
    c.compose(mat,qubits=range(mat.num_qubits),inplace=True)
    meta=frame.canonical_decoder(w)
    meta.update(output_rowops=[list(x) for x in ops],affine_constant=constant,affine_linear=linear,
        affine_stripped=readout!='canonical',terminal_relative_phase=True,
        nonlinear_output_terms=sum(k.bit_count()>1 for d in retained for k in d))
    return c,meta,p,prep

def validate_case(c,meta,p,prep,readout):
    m=p.m;n=2*p.w-3;v=Statevector.from_instruction(c).data;a=Statevector.from_instruction(prep).data
    expected={};good=0;checks=0
    for x in range(1<<m):
        allowed=p.supports(x);want=1/p.size if allowed else 0
        assert abs(abs(a[x])**2-want)<1e-9,(p.N,p.kind,x,a[x],want)
        if allowed:
            pp=p.p0+2*x;qq=p.N*pow(pp,-1,1<<p.w)%(1<<p.w)
            word=x|((qq>>1)<<m);expected[word]=want
            if pp*qq==p.N:good+=1
            checks+=1
    got={}
    for raw,amp in enumerate(v):
        if abs(amp)>1e-10:
            assert raw<1<<n,'dirty workspace'
            word=frame.decode_word(raw,p.w,meta);got[word]=abs(amp)**2
    err=max(abs(got.get(x,0)-expected.get(x,0)) for x in set(got)|set(expected))
    assert err<1e-8,(p.N,p.kind,readout,err)
    return dict(N=p.N,width=p.w,modulus_width=2*p.w,readout=readout,**p.info(),ideal_success=good/p.size,
                support_arithmetic_checks=checks,probability_validation_max_error=err,data_qubits=n,
                logical_ops=dict(c.count_ops()),prep_ops=dict(prep.count_ops()),logical_depth=c.depth(),
                workspace_qubits=c.num_qubits-n,decoder=meta,no_amplification=True)
def risk(isa,b):
    # Gate error proxy from current calibration; not a fidelity guarantee.
    value=0.;unknown=0
    for ins in isa.data:
        name=ins.operation.name
        if name in ('barrier','delay'):continue
        ix=tuple(isa.find_bit(q).index for q in ins.qubits)
        try:
            e=b.target[name][ix].error
            if e is not None and 0<=float(e)<1:value-=math.log1p(-float(e))
            else:unknown+=1
        except Exception:unknown+=1
    return value,unknown

def sentinel(b,phys,kind,prov):
    c=QuantumCircuit(len(phys));cr=ClassicalRegister(len(phys),'meas');c.add_register(cr)
    if kind=='one':c.x(range(len(phys)))
    if kind=='ramsey8us':
        dt=float(b.dt);ticks=max(16,round(8e-6/dt/16)*16)
        c.h(range(len(phys)));c.delay(ticks,range(len(phys)),unit='dt');c.h(range(len(phys)))
    c.measure(range(len(phys)),cr)
    pm=generate_preset_pass_manager(backend=b,optimization_level=1,seed_transpiler=89,initial_layout=phys)
    return attach(pm.run(c),prov)

def main():
    d=dict(experiment='CCI_GSC_public_prior',research_lead='Chase Lunsford / CaMaLabs',
           utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
           status='PREFLIGHT_PENDING',paid_runtime_authorized=False,simulator_fallback=False,no_postselection=True,
           shots_per_circuit=SHOTS,max_jobs=1,max_execution_time_seconds_per_job=CAP,native_twoq_cap=TWO_CAP,
           native_depth_cap=DEPTH_CAP,comparison='Broad and explicitly balanced priors; fixed public small-prime wheel; exact conditioned quotient with public constant folding; no amplification; same-job calibration witnesses')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return 1
    try:
        rows=[];empty=[]
        for N,w in SPECS:
            for kind in PRIORS:
                for readout in ('encoded','canonical'):
                    obj=compile_case(N,w,kind,readout)
                    if obj is None:empty.append(dict(N=N,width=w,prior=kind,readout=readout));continue
                    c,meta,p,prep=obj;s=validate_case(c,meta,p,prep,readout)
                    rows.append((c,s))
        d['ideal']=[s for _,s in rows];d['empty_prior']=empty;save(d)
        print(json.dumps(dict(validation='PASS',rows=len(rows),results=[(s['N'],s['prior'],s['readout'],s['candidate_count'],s['ideal_success']) for _,s in rows])),flush=True)
        token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
        if not token:raise RuntimeError('Missing IBM credential')
        opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
        if os.getenv('IBM_QUANTUM_INSTANCE','').strip():opts['instance']=os.getenv('IBM_QUANTUM_INSTANCE').strip()
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service)
        b=service.backend('ibm_fez')
        if b.configuration().simulator is not False or not b.status().operational:raise RuntimeError('Fez unavailable')
        assert_open_plan_submission(service,b);prov=snapshot(b,OUT,'preflight');d['calibration']=prov
        graph,quality,errors=topo.backend_graph(b);pre=[];cs=[];audit=[];skipped=[]
        for c,s in rows:
            n=s['data_qubits'];name=f"N{s['N']}_{s['prior']}_{s['readout']}"
            z=c.copy();cr=ClassicalRegister(n,'meas');z.add_register(cr);z.measure(range(n),cr)
            layouts=[None]+topo.layouts(b,z,c.num_qubits,graph,quality,errors)[:2];items=[]
            for layout in layouts:
                for seed in (89,117,2075,313):
                    try:
                        pm=generate_preset_pass_manager(backend=b,optimization_level=3,seed_transpiler=seed,
                            initial_layout=list(layout) if layout is not None else None,routing_method='sabre')
                        isa=attach(pm.run(z),prov);two,depth,used=native_stats(isa);r,u=risk(isa,b)
                        try:dur=float(isa.estimate_duration(b.target,unit='s'))
                        except Exception:dur=None
                        row=dict(s,name=name,seed=seed,layout=list(layout) if layout is not None else None,native_twoq=two,
                             native_depth=depth,physical_qubits=used,calibration_gate_risk=r,unknown_gate_errors=u,estimated_duration_seconds=dur)
                        audit.append({k:v for k,v in row.items() if k!='decoder'});items.append((row,isa))
                    except Exception as e:audit.append(dict(name=name,seed=seed,reason=str(e)[:150]))
            if not items:continue
            # Feasible first; resource cost and estimated calibrated error
            # decide the layout before any factor outcome is available.
            row,isa=min(items,key=lambda a:(a[0]['native_twoq']>TWO_CAP or a[0]['native_depth']>DEPTH_CAP,
                 a[0]['native_twoq'],a[0]['calibration_gate_risk'],a[0]['native_depth']))
            for label,qc in [('logical',z),('native',isa)]:
                with (OUT/f'{name}_{label}.qpy').open('wb') as f:qpy.dump(qc,f)
            if row['native_twoq']>TWO_CAP or row['native_depth']>DEPTH_CAP:skipped.append(dict(row,reason='Common caps'))
            else:pre.append(row);cs.append(isa)
        # Prespecified matched groups prioritized for N5293, N17947 then N1591.
        selected=list(range(min(32,len(pre))))
        d['unsubmitted']=[r for i,r in enumerate(pre) if i not in selected];pre=[pre[i] for i in selected];cs=[cs[i] for i in selected]
        d.update(preflight=pre,preflight_audit=audit,skipped=skipped);save(d)
        if not cs:
            d['status']='PREFLIGHT_ONLY';save(d);print(json.dumps(d,default=str),flush=True);return 0
        ref=next((r for r in pre if r['N']==5293 and r['prior']=='balanced_wheel' and r['readout']=='canonical'),pre[0])
        phys=ref['physical_qubits'][:6];kinds=('zero','one','ramsey8us')
        sent=[];sent_names=[]
        for kind in kinds:
            try:sent.append(sentinel(b,phys,kind,prov));sent_names.append(kind)
            except Exception as e:d.setdefault('sentinel_preflight_errors',[]).append(dict(kind=kind,reason=str(e)[:250]))
        d['sentinel_physical_qubits']=phys;d['sentinel_kinds']=sent_names
        d['sentinel_note']='Sentinels bracket factor PUBs in submission order; actual device execution ordering is not asserted. No result correction or postselection.'
        sampler=SamplerV2(mode=b,options={'max_execution_time':CAP,'dynamical_decoupling':{'enable':False},'twirling':{'enable_gates':False,'enable_measure':False}})
        assert assert_open_plan_submission(service,b)['open_plan_verified']
        d['status']='SUBMISSION_ATTEMPT';save(d)
        job=sampler.run(sent+cs+sent,shots=SHOTS);d['job_id']=job.job_id();save(d);print(json.dumps(dict(job_id=d['job_id'])),flush=True)
        result=job.result(timeout=600);L=len(sent);assert len(result)==len(cs)+2*L
        out=[]
        for j,s in enumerate(pre):
            raw=result[L+j].data.meas.get_counts();total=sum(raw.values());decoded=Counter();hits=Counter()
            for bit,v in raw.items():
                x=frame.decode_word(int(bit,2),s['width'],s['decoder']);decoded[format(x,f"0{s['data_qubits']}b")]+=v
                p,q=decode(x,s['width'])
                if p*q==s['N']:hits[f'{p}x{q}']+=v
            assert total==sum(decoded.values()) and len(raw)==len(decoded)
            count=sum(hits.values());out.append(dict(s,raw_counts=raw,decoded_counts=dict(decoded),shots=total,
                correct_pair_count=count,correct_factor_pair_counts=dict(hits),unconditional_success=count/total))
        witnesses=[]
        for side,offset in [('before',0),('after',L+len(cs))]:
            for j,kind in enumerate(sent_names):
                raw=result[offset+j].data.meas.get_counts();total=sum(raw.values())
                expect=1 if kind=='one' else 0
                rates=[sum(v for bit,v in raw.items() if (int(bit,2)>>i&1)==expect)/total for i in range(len(phys))]
                witnesses.append(dict(side=side,kind=kind,raw_counts=raw,expected_bit_rates=rates,shots=total))
        d.update(status='MEASURED_REAL_QPU',results=out,witnesses=witnesses,post_calibration=snapshot(b,OUT,'post_run'))
        save(d);print(json.dumps(d,default=str),flush=True);return 0
    except Exception as e:
        import traceback
        traceback.print_exc();d.update(status='STOPPED_NO_RETRY',reason=type(e).__name__+': '+str(e)[:400]);save(d)
        print(json.dumps(d,default=str),flush=True);return 1
if __name__=='__main__':raise SystemExit(main())
