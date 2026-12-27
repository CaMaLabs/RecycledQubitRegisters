"""Screen complete matched CCI versus exact-phase Grover pilot on IBM Fez.
Candidate choice uses partial-predicate counts and native gate costs only.
No new submission unless all controls fit and CCI has lower ideal expected
native two-qubit cost than exact-phase full-oracle Grover.
"""
import os,json,math,time,hashlib
from datetime import datetime,timezone
from pathlib import Path
import numpy as np
from qiskit import QuantumCircuit,ClassicalRegister,qpy
from qiskit.circuit.library import DiagonalGate
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
import qrr_cci_winning_fez as h
import qrr_cci_winning_reintegration as e
import qrr_cci_reflection_compression as comp
from qrr_cci_sparse_verify import sparse
from ibm_runtime_guard import assert_open_plan_submission

OUT=Path("cci_reflection_fez");OUT.mkdir(exist_ok=True)
d=dict(experiment="CCI compressed reflection vs exact Grover",source_sim_run=52064922275,
status="PREFLIGHT",new_submissions=0,paid_runtime_authorized=False,no_postselection=True,
caps=dict(twoq=h.TWO_CAP,depth=h.DEPTH_CAP,duration=h.DURATION_CAP,shots=h.SHOTS),screen=[],native_preflight=[])
def save():
    (OUT/"receipt.json").write_text(json.dumps(d,default=str,indent=2)+"\n")
    print(json.dumps(d,default=str),flush=True)
def primes(w):
    return [x for x in range((1<<(w-1))+1,1<<w,2) if all(x%d for d in range(3,math.isqrt(x)+1,2))]
def pad(q,w):
    a=QuantumCircuit(2*w+1);a.compose(q,range(2*w),inplace=True);return a
def phase_flag(w,f,angle):
    q=QuantumCircuit(2*w+1);flag=2*w;u=q.copy()
    for m in sorted(f):
        bits=[j+1 for j in range(w-2) if m>>j&1]
        if not bits:u.x(flag)
        elif len(bits)==1:u.cx(bits[0],flag)
        else:u.mcx(bits,flag)
    q.compose(u,inplace=True);q.p(float(angle),flag);q.compose(u.inverse(),inplace=True);return q
def phase_diagonal(w,diagram,angle):
    q=QuantumCircuit(2*w+1);r=w-2
    q.append(DiagonalGate([np.exp(1j*angle*diagram.evaluate(x)) for x in range(1<<r)]),range(1,w-1));return q
def exact_grover(w,qq,full):
    r=w-2;theta=math.asin(math.sqrt(2/(1<<r)));k=int(math.floor(math.pi/(4*theta)-.5))
    u,v=math.cos((2*k+1)*theta),math.sin((2*k+1)*theta);c,b=math.cos(theta),math.sin(theta)
    gamma=math.acos(float(np.clip(u*(.5-c*c)/(c*b*v),-1,1)))
    phi=float(np.angle(1-u/(c*(c*u+b*v*np.exp(1j*gamma)))))
    init=pad(h.init(w),w);Z=pad(e.mark(2*w,list(range(1,w-1)),0),w);O=pad(h.phase(w,full),w)
    diagram=comp.Diagram(full,r)
    zero=comp.Diagram(h.anf([1]+[0]*((1<<r)-1),r),r)
    variants=[]
    for name,fn in (("flag",lambda x,a:phase_flag(w,x.f,a)),("diagonal",lambda x,a:phase_diagonal(w,x,a))):
        q=init.copy()
        for _ in range(k):
            q.compose(O,inplace=True);q.compose(init.inverse(),inplace=True);q.compose(Z,inplace=True);q.compose(init,inplace=True)
        q.compose(fn(diagram,gamma),inplace=True);q.compose(init.inverse(),inplace=True);q.compose(fn(zero,phi),inplace=True);q.compose(init,inplace=True)
        q.compose(pad(h.readout(w,qq),w),inplace=True)
        variants.append((name,q,e.count(q,level=3)))
    return variants,k,gamma,phi
def ideal(w,N,q):
    st,peak,_=sparse(q);tot=0.
    for z,a in st.items():
        assert z>>(2*w)==0,"dirty flag"
        x=z&((1<<w)-1);y=(z>>w)&((1<<w)-1)
        if x*y==N and x>1 and y>1:tot+=abs(a)**2
    return float(tot),peak
def measure(w,q):
    q=q.copy();m=ClassicalRegister(2*w,"meas");q.add_register(m);q.measure(range(2*w),m);return q
def main():
    assert os.environ.get("GITHUB_RUN_ATTEMPT","1")=="1"
    candidates=[]
    # Benchmark numbers are generated from primes; their factors never
    # enter circuit construction. Select solely by partial-prefix counts.
    for w in (6,7):
        M=1<<(w-2);pool=primes(w)
        for i,p in enumerate(pool):
            for q0 in pool[i+1:]:
                N=p*q0;start=time.monotonic()
                qq,acc,_,secs=h.polynomials(w,N);full=comp.pred(acc,w,N,w)
                possibilities=[]
                for end in range(1,w):
                    f=comp.pred(acc,w,N,end);B=comp.Diagram(f,w-2);c=B.count(B.root,w-3)
                    s=comp.ideal_three(M,c,1,1)
                    if c<=2 or s<.98:continue
                    g,b=comp.weight_values(M,c,1)
                    for method in ("mux","mobius","isometry"):
                        P=comp.weighted_prep(w,B,g,b,method)
                        q=comp.finish(w,P,h.phase(w,full),qq,1)
                        stats=e.count(q,level=3)
                        possibilities.append((stats["cx"],stats["depth"],end,method,c,s,q))
                if not possibilities:continue
                _,_,end,method,c,s,q=min(possibilities,key=lambda z:z[:4])
                C=pad(q,w);pcci,peak=ideal(w,N,C);assert abs(pcci-s)<1e-8
                ev,k,gamma,phi=exact_grover(w,qq,full)
                for name,E,cost in ev:
                    pe,_=ideal(w,N,E);assert pe>1-1e-8,(N,name,pe)
                Ename,E,ecost=min(ev,key=lambda z:(z[2]["cx"],z[2]["depth"]))
                G=pad(comp.finish(w,h.init(w),h.phase(w,full),qq,max(0,round(math.pi/(4*math.asin(math.sqrt(2/M)))-.5))),w)
                B=pad(comp.finish(w,h.init(w),h.phase(w,full),qq,0),w)
                meta=dict(N=N,width=w,prefix=end,prefix_count=c,method=method,cci_ideal=pcci,cci_all_to_all=e.count(C,level=3),exact_grover_all_to_all=ecost,exact_grover_phase_method=Ename,exact_grover_ordinary_rounds=k,exact_gamma=gamma,exact_phi=phi,logical_peak=peak,synthesis_and_compile_seconds=time.monotonic()-start)
                d["screen"].append(meta)
                # Preflight ranking is transparent. Never measure factor
                # answers in selection; exact simulator outcomes validate.
                ratio=meta["cci_all_to_all"]["cx"]/max(pcci,1e-15)/max(ecost["cx"],1)
                candidates.append((ratio,meta,[(name,measure(w,z),ideal(w,N,z)[0]) for name,z in (("conditioned_zero",B),("cci_compressed",C),("grover_integer",G),("grover_exact",E))]))
    save()
    assert candidates
    service=QiskitRuntimeService(channel="ibm_quantum_platform",token=os.environ["IBM_QUANTUM_API_KEY"],plans_preference=["open"],region="us-east",**({"instance":os.environ["IBM_QUANTUM_INSTANCE"]} if os.getenv("IBM_QUANTUM_INSTANCE","").strip() else {}))
    assert_open_plan_submission(service)
    b=service.backend("ibm_fez");assert b.configuration().simulator is False and b.status().operational
    assert assert_open_plan_submission(service,b)["open_plan_verified"]
    d["backend"]=b.name;d["open_plan_verified"]=True
    cal=b.properties(refresh=True);assert cal is not None
    cp=OUT/"calibration.json";cp.write_text(json.dumps(cal.to_dict(),default=str,indent=2)+"\n")
    d["calibration_sha256"]=hashlib.sha256(cp.read_bytes()).hexdigest()
    selected=[]
    # Only the strongest compiled logical candidates are routed. Complete
    # triplets plus the ordinary integer Grover control share one layout.
    for ratio,meta,arms in sorted(candidates,key=lambda z:(z[0],z[1]["N"]))[:10]:
        Options=[]
        for seed in (89,117,2075):
            try:
                c0=h.compile_one(arms[1][1],b,seed);layout=c0.layout.initial_index_layout(filter_ancillas=True)
                trial=[]
                for mode,q,p in arms:
                    isa=h.compile_one(q,b,seed,layout)
                    md=dict(meta,mode=mode,ideal_success=p,layout=layout,seed=seed,**h.stats(isa,b))
                    trial.append((md,isa));d["native_preflight"].append(md)
                cci=trial[1][0];exact=trial[3][0]
                if all(m["resource_feasible"] for m,q in trial) and cci["native_twoq"]/cci["ideal_success"]<exact["native_twoq"]/exact["ideal_success"]:
                    Options.append(trial)
            except Exception as exc:d["native_preflight"].append(dict(N=meta["N"],seed=seed,error=str(exc)[:300]))
        if Options:
            best=min(Options,key=lambda t:(sum(m["native_twoq"] for m,q in t),sum(m["native_depth"] for m,q in t)))
            selected.extend(best)
        if len(selected)>=12:break
    d["selected"]=[m for m,q in selected];save()
    if not selected:
        d["status"]="NO_MATCHED_NATIVE_ADVANTAGE_WITHIN_CAP";save();return
    for m,q in selected:
        path=OUT/f"N{m['N']}_{m['mode']}.qpy"
        with path.open("wb") as f:qpy.dump(q,f)
        m["qpy_sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
    assert assert_open_plan_submission(service,b)["open_plan_verified"]
    sampler=SamplerV2(mode=b,options={"max_execution_time":30,"dynamical_decoupling":{"enable":False},"twirling":{"enable_gates":False,"enable_measure":False}})
    job=sampler.run([q for m,q in selected],shots=h.SHOTS)
    d.update(status="SUBMITTED_REAL_QPU",new_submissions=1,job_id=job.job_id());save()
    result=job.result(timeout=1500);assert len(result)==len(selected)
    rows=[]
    for pub,(m,q) in zip(result,selected):
        a=h.assess(pub.data.meas.get_counts(),m["width"],m["N"]);rows.append(dict(m,**a,shots=h.SHOTS,expected_native_twoq_per_success=m["native_twoq"]/a["unconditional_success"] if a["unconditional_success"] else None))
    d.update(status="MEASURED_REAL_QPU",results=rows);save()
if __name__=="__main__":
    try:main()
    except Exception as exc:d.update(status="STOPPED_NO_RETRY",reason=type(exc).__name__+": "+str(exc)[:500]);save();raise
