#!/usr/bin/env python3
"""IBM Fez arithmetic-conditioned CHSH: native preflight and guarded real QPU.

Four basis settings, each with one postselected partial arithmetic input.
Uses independently validated qrr_optimized_partial_projection_chsh module.
Default is NO-SUBMISSION preflight. Only submits if explicit environment
ALLOW_QPU_SUBMISSION=true and active IBM Runtime instance verified Open Plan.
Never logs API keys, credentials or full instance CRNs.
"""
from __future__ import annotations
import argparse,json,os,math
from datetime import datetime,timezone
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import SamplerV2
from qrr_optimized_partial_projection_chsh import (
    SETTINGS,make,decode_rows,evaluate)
from qrr_ibm_conditional_projection_pilot import service_for_open_plan
from ibm_runtime_guard import assert_open_plan_submission

MAX_SHOTS=1024

def emit(event,**kw):print(json.dumps(dict(event=event,**kw),sort_keys=True),flush=True)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--mode",choices=("preflight","submit"),default="preflight")
    parser.add_argument("--n",type=int,choices=(143,209),required=True)
    parser.add_argument("--shots",type=int,default=512)
    parser.add_argument("--backend",default="ibm_fez")
    parser.add_argument("--state",choices=("coherent","separable"),default="coherent")
    parser.add_argument("--layout-mode",choices=("baseline","qrr-optimized"),default="baseline")
    args=parser.parse_args()
    if not 128<=args.shots<=MAX_SHOTS:raise ValueError("shots out of fixed budget")
    emit("chsh_hardware_preparation",N=args.n,mode=args.mode,
         shots_per_setting=args.shots,settings=["00","01","10","11"],
         backend=args.backend,state=args.state,layout_mode=args.layout_mode,UTC=datetime.now(timezone.utc).isoformat())
    service=service_for_open_plan()
    backend=service.backend(args.backend)
    if backend.configuration().simulator:raise RuntimeError("Not a physical IBM backend")
    optimization_level=3 if args.layout_mode=="qrr-optimized" else 1
    manager=generate_preset_pass_manager(backend=backend,optimization_level=optimization_level,seed_transpiler=8776)
    compiled=[]
    if args.state=="separable":
        from qrr_chsh_matched_separable_control import make_dephased
        constructor=make_dephased
    else:
        constructor=make
    for a,b in SETTINGS:
        logical=constructor(args.n,a,b)
        isa=manager.run(logical)
        ops={str(k):int(v) for k,v in isa.count_ops().items()}
        if ops.get("if_else",0)!=2:raise RuntimeError(("dynamic condition not preserved",ops))
        if ops.get("measure",0)<1:raise RuntimeError("Missing measurement")
        emit("chsh_native_preflight",N=args.n,state=args.state,layout_mode=args.layout_mode,optimization_level=optimization_level,setting=f"{a}{b}",
             qubits=logical.num_qubits,depth=isa.depth(),
             native_cz=ops.get("cz",0),native_ops=ops)
        compiled.append(isa)
    receipt=assert_open_plan_submission(service,backend)
    emit("open_plan_receipt",backend=args.backend,plan=receipt["plan"],
         open_plan_verified=receipt["open_plan_verified"])
    if args.mode=="preflight":
        emit("chsh_ready_no_submission",N=args.n,submitted=False)
        return
    if os.environ.get("ALLOW_QPU_SUBMISSION")!="true":
        raise RuntimeError("Explicit ALLOW_QPU_SUBMISSION=true required")
    # One more guard immediately before the actual SamplerV2 submission.
    assert_open_plan_submission(service,backend)
    sampler=SamplerV2(mode=backend)
    job=sampler.run(compiled,shots=args.shots)
    emit("chsh_real_hardware_submitted",backend=args.backend,
         job_id=job.job_id(),N=args.n,state=args.state,layout_mode=args.layout_mode,
         shots_per_setting=args.shots,total_shots=4*args.shots)
    result=job.result()
    if len(result)!=4:raise RuntimeError("Wrong number of IBM Sampler PUB results")
    records=[]
    fields=("target","lower_matches","product_matches",
            "measured_lower","measured_product")
    for idx,(a,b) in enumerate(SETTINGS):
        pub=result[idx]
        rows={name:getattr(pub.data,name).get_bitstrings() for name in fields}
        row=decode_rows(rows,args.n,a,b)
        if row["shots"]!=args.shots:raise AssertionError("Missing shot data")
        records.append(row)
        emit("chsh_real_hardware_setting",state=args.state,layout_mode=args.layout_mode,**{k:v for k,v in row.items() if k!="event"})
    aggregate=evaluate(records)
    emit("chsh_real_hardware_aggregate",state=args.state,layout_mode=args.layout_mode,**{k:v for k,v in aggregate.items() if k!="event"})

if __name__=="__main__":main()
