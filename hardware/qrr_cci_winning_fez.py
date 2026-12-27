"""One guarded Fez batch for exact compact CCI vs matched Grover.
Compact coordinate change: operate on direct free p bits, symbolically derive
q and product predicates, and coherently restore canonical p,q before readout.
Bounded ANF synthesis can be exponential; this is not a scalable oracle claim.
"""
import os,sys,json,math,time,hashlib
from datetime import datetime,timezone
from pathlib import Path
from collections import defaultdict
import numpy as np
from qiskit import QuantumCircuit,ClassicalRegister,qpy
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
import qrr_cci_winning_reintegration as e
from qrr_cci_sparse_verify import sparse
from ibm_runtime_guard import assert_open_plan_submission

CASES=[(8,40301),(6,2491),(5,899),(5,391),(5,323),(5,437),(5,667)]
TWO_CAP=120;DEPTH_CAP=340;DURATION_CAP=10e-6;SHOTS=512;MAX_GROUPS=4
OUT=Path("fez_reintegration");OUT.mkdir(exist_ok=True)
d=dict(experiment="CCI winning architecture compact GSC Fez",simulator_fallback=False,
       source_simulation=52062505448,source_exact_validation=52062704247,
       status="PREFLIGHT",new_submissions=0,paid_runtime_authorized=False,
       caps=dict(native_twoq=TWO_CAP,native_depth=DEPTH_CAP,duration_seconds=DURATION_CAP,shots=SHOTS,groups=MAX_GROUPS),preflight=[],logical=[],no_postselection=True)
def save():
    (OUT/"receipt.json").write_text(json.dumps(d,default=str,indent=2)+"\n")
    print(json.dumps(d,default=str),flush=True)
def xor(a,b):return a^b
def mul(a,b):
    out=set()
    for x in a:
        for y in b:out.symmetric_difference_update((x|y,))
    return frozenset(out)
ONE=frozenset((0,));ZERO=frozenset()
def anf(values,r):
    a=list(values)
    for i in range(r):
        for k in range(1<<r):
            if k>>i&1:a[k]^=a[k^(1<<i)]
    return frozenset(k for k,v in enumerate(a) if v)
def polynomials(w,N):
    start=time.monotonic();r=w-2
    # The only enumerated preparation function is the modular inverse,
    # identical to the pinned CCI input preparation. No factor search.
    pvals=[(1<<(w-1))+1+2*k for k in range(1<<r)]
    qvals=[N*pow(p,-1,1<<w)%(1<<w) for p in pvals]
    pp=[ONE]+[frozenset((1<<i,)) for i in range(r)]+[ONE]
    qq=[anf([(q>>j)&1 for q in qvals],r) for j in range(w)]
    # Symbolic full product with Boolean carry propagation, not a factor lookup.
    acc=[ZERO]*(2*w)
    for j in range(w):
        carry=ZERO
        for k in range(2*w):
            x=acc[k];y=mul(pp[k-j],qq[j]) if 0<=k-j<w else ZERO
            z=xor(xor(x,y),carry);carry=xor(mul(x,y),mul(carry,xor(x,y)));acc[k]=z
        assert not carry
    assert all(acc[j]==(ONE if (N>>j)&1 else ZERO) for j in range(w))
    def predicate(end):
        f=ONE
        for j in range(w,w+end):
            b=acc[j] if N>>j&1 else xor(ONE,acc[j])
            f=mul(f,b)
        return f
    polys={end:predicate(end) for end in (w//2,w)}
    return qq,acc,polys,time.monotonic()-start
def phase(w,poly):
    q=QuantumCircuit(2*w)
    for mask in sorted(poly):
        a=[i+1 for i in range(w-2) if mask>>i&1]
        if not a:q.global_phase+=math.pi
        elif len(a)==1:q.z(a[0])
        elif len(a)==2:q.cz(*a)
        else:q.h(a[-1]);q.mcx(a[:-1],a[-1]);q.h(a[-1])
    return q
def init(w):
    q=QuantumCircuit(2*w);q.h(range(1,w-1));return q
def readout(w,qq):
    q=QuantumCircuit(2*w);q.x(0);q.x(w-1)
    for j,p in enumerate(qq):
        for mask in sorted(p):
            a=[i+1 for i in range(w-2) if mask>>i&1]
            if not a:q.x(w+j)
            elif len(a)==1:q.cx(a[0],w+j)
            elif len(a)==2:q.ccx(*a,w+j)
            else:q.mcx(a,w+j)
    return q
def build(w,N,s,qq,polys):
    A=init(w);Z=e.mark(2*w,list(range(1,w-1)),0)
    for end,r in s:
        prev=A.copy();O=phase(w,polys[end])
        for _ in range(r):
            A.compose(O,inplace=True);A.compose(prev.inverse(),inplace=True);A.compose(Z,inplace=True);A.compose(prev,inplace=True)
    A.compose(readout(w,qq),inplace=True);return A
def ideal_check(w,N,s,q):
    p,qq,res,_=e.domain(w,N);a=np.ones(len(p))/np.sqrt(len(p))
    for end,r in s:
        prev=a.copy()
        for _ in range(r):
            a*=np.where((res&((1<<end)-1))==0,-1,1);a=2*prev*np.dot(prev,a)-a
    expected={int(x)|(int(y)<<w):complex(v) for x,y,v in zip(p,qq,a) if abs(v)>1e-13}
    st,peak,gates=sparse(q);overlap=sum(np.conj(v)*st.get(k,0) for k,v in expected.items())
    assert abs(abs(overlap)-1)<1e-8,(w,N,s,overlap)
    phase0=overlap/abs(overlap)
    err=max(abs(st.get(k,0)-phase0*expected.get(k,0)) for k in set(st)|set(expected))
    assert err<1e-8
    return dict(ideal_success=float(sum(a[res==0]**2)),amplitude_error=float(err),sparse_peak=peak,canonical_output=True)
def stats(q,b):
    two=sum(len(g.qubits)==2 and g.operation.name!="barrier" for g in q.data);dep=q.depth()
    try:dur=float(q.estimate_duration(b.target,unit="s"))
    except Exception:dur=None
    return dict(native_twoq=int(two),native_depth=int(dep),estimated_duration_seconds=dur,resource_feasible=two<=TWO_CAP and dep<=DEPTH_CAP and dur is not None and dur<=DURATION_CAP)
def compile_one(q,b,seed,layout=None):
    kw=dict(backend=b,optimization_level=3,seed_transpiler=seed,routing_method="sabre")
    if layout is not None:kw["initial_layout"]=list(layout)
    return generate_preset_pass_manager(**kw).run(q)
def measure(q):
    q=q.copy();c=ClassicalRegister(q.num_qubits,"meas");q.add_register(c);q.measure(range(c.size),c);return q
def assess(counts,w,N):
    assert sum(counts.values())==SHOTS
    pairs={};correct=0
    for bit,val in counts.items():
        z=int(bit.replace(" ",""),2);a=z&((1<<w)-1);b=z>>w
        if a*b==N and a>1 and b>1:
            correct+=val;pairs[f"{a}x{b}"]=pairs.get(f"{a}x{b}",0)+val
    p=correct/SHOTS;z=1.96;half=z*math.sqrt(p*(1-p)/SHOTS+z*z/(4*SHOTS*SHOTS))/(1+z*z/SHOTS)
    center=(p+z*z/(2*SHOTS))/(1+z*z/SHOTS)
    return dict(correct_pair_count=correct,unconditional_success=p,wilson95=[max(0,center-half),min(1,center+half)],correct_pairs=pairs,raw_counts=counts)
def main():
    assert os.environ.get("GITHUB_RUN_ATTEMPT","1")=="1","No repeat submission"
    bundles=[]
    # Full 2w logical factor words are physically measured; all q bits are
    # coherently materialized. No classical reconstruction of factor answers.
    for w,N in CASES:
        qq,acc,polys,secs=polynomials(w,N)
        theta=math.asin(math.sqrt(2/(1<<(w-2))))
        k=max(0,round(math.pi/(4*theta)-.5))
        S={"conditioned_zero":(),"cci_recursive":((w//2,1),(w,1)),"grover_max_first":((w,k),)}
        rows=[]
        for mode,s in S.items():
            q=build(w,N,s,qq,polys);m=ideal_check(w,N,s,q)
            m.update(N=N,width=w,mode=mode,schedule=s,qubits=2*w,prep_table_entries=1<<(w-2),quotient_anf_terms=sum(len(x) for x in qq),product_anf_terms=sum(len(x) for x in acc),predicate_anf_terms={k:len(v) for k,v in polys.items()},classical_synthesis_seconds=secs,oracle_encoding="symbolic_product_prefix_ANF")
            d["logical"].append(m);rows.append((m,measure(q)))
        bundles.append(rows)
    save()
    token=os.environ.get("IBM_QUANTUM_API_KEY","").strip();assert token
    kw=dict(channel="ibm_quantum_platform",token=token,plans_preference=["open"],region="us-east")
    if os.getenv("IBM_QUANTUM_INSTANCE","").strip():kw["instance"]=os.environ["IBM_QUANTUM_INSTANCE"].strip()
    service=QiskitRuntimeService(**kw);assert_open_plan_submission(service)
    b=service.backend("ibm_fez");assert b.configuration().simulator is False and b.status().operational
    plan=assert_open_plan_submission(service,b);d["open_plan_verified"]=plan["open_plan_verified"];d["backend"]=b.name
    props=b.properties(refresh=True);assert props is not None
    cp=OUT/"fez_calibration.json";cp.write_text(json.dumps(dict(captured_at=datetime.now(timezone.utc).isoformat(),properties=props.to_dict()),default=str,indent=2)+"\n")
    d["calibration_sha256"]=hashlib.sha256(cp.read_bytes()).hexdigest()
    # Full restored circuit diagnostic: actual native compilation, no submission.
    for w,N in ((4,143),(8,40301)):
        q=e.assemble(w,N,"cabr_gsc",((w//2,1),(w,1)))
        c=compile_one(measure(q),b,89)
        d["preflight"].append(dict(N=N,width=w,mode="full_reintegrated_reference_not_submitted",**stats(c,b)))
    chosen=[]
    for rows in bundles:
        # Choose matched common input placement, solely on compiler costs,
        # not on successful factor counts or hardware training outcomes.
        options=[]
        for seed in (89,117,2075):
            try:
                initial=compile_one(rows[1][1],b,seed)
                layout=initial.layout.initial_index_layout(filter_ancillas=True)
                assert len(layout)==rows[1][1].num_qubits
                trial=[]
                for row,q in rows:
                    c=compile_one(q,b,seed,layout);m=dict(row,layout=layout,seed=seed,**stats(c,b))
                    trial.append((m,c))
                d["preflight"].extend(m for m,c in trial)
                if all(m["resource_feasible"] for m,c in trial):
                    options.append(trial)
            except Exception as exc:
                d["preflight"].append(dict(N=rows[0][0]["N"],seed=seed,error=type(exc).__name__+": "+str(exc)[:200]))
        if options and len(chosen)//3<MAX_GROUPS:
            trial=min(options,key=lambda t:(sum(m["native_twoq"] for m,c in t),sum(m["native_depth"] for m,c in t)))
            chosen.extend(trial)
    d["selected"]=[m for m,c in chosen];save()
    if not chosen:
        d["status"]="BLOCKED_NO_MATCHED_GROUP_WITHIN_CAP";save();return
    for m,c in chosen:
        p=OUT/f"N{m['N']}_{m['mode']}.qpy"
        with p.open("wb") as f:qpy.dump(c,f)
        m["qpy_sha256"]=hashlib.sha256(p.read_bytes()).hexdigest()
    assert assert_open_plan_submission(service,b)["open_plan_verified"]
    sampler=SamplerV2(mode=b,options={"max_execution_time":30,"dynamical_decoupling":{"enable":False},"twirling":{"enable_gates":False,"enable_measure":False}})
    job=sampler.run([c for m,c in chosen],shots=SHOTS)
    d.update(status="SUBMITTED_REAL_QPU",new_submissions=1,job_id=job.job_id());save()
    result=job.result(timeout=1500);assert len(result)==len(chosen)
    results=[]
    for pub,(m,c) in zip(result,chosen):
        a=assess(pub.data.meas.get_counts(),m["width"],m["N"])
        results.append(dict(m,shots=SHOTS,**a,expected_native_twoq_per_success=m["native_twoq"]/a["unconditional_success"] if a["unconditional_success"] else None))
    d.update(status="MEASURED_REAL_QPU",results=results);save()
if __name__=="__main__":
    try:main()
    except Exception as exc:
        d.update(status="STOPPED_NO_RETRY",reason=type(exc).__name__+": "+str(exc)[:500]);save();raise
