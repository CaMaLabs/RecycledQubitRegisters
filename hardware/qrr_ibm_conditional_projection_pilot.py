#!/usr/bin/env python3
"""IBM hardware-ready pilot for conditional quantum arithmetic Bell witnesses.

Modes:
  aer            : Aer validation, no network or QPU.
  ibm-preflight  : fetch live IBM Fez target and transpile, NO submission.
  ibm-submit     : submit ONLY after explicit ALLOW_QPU_SUBMISSION=true AND
                   fail-closed Open Plan verification immediately before run.

Prepared experiments reuse the independently tested physical circuit builder
qrr_scaled_partial_arithmetic_bell_n143_n209.make(N,t,arm).
The Sampler output is decoded by named ClassicalRegisters (not guessed
big-endian flattened strings). Metrics are noise tolerant, unlike Aer assertions.
No secret factors enter the circuit, no quantum factoring speedup is claimed.
"""
from __future__ import annotations
import argparse
import json
import os
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path

from qiskit import transpile
from qiskit_aer import AerSimulator
from qrr_scaled_partial_arithmetic_bell_n143_n209 import make as make_ripple

def make(N,t,arm):
    method=os.environ.get('QRR_MULTIPLIER','ripple')
    if method=='ripple':return make_ripple(N,t,arm)
    if method=='anf':
        from qrr_optimized_partial_projection_anf import make as make_anf
        return make_anf(N,t,arm)
    raise ValueError('QRR_MULTIPLIER must be ripple or anf')

ARMS=("z","bell_inverse","dephased_inverse")
ALL_N=(143,209)
ALL_T=(1,2,3)
DEFAULT_BACKEND="ibm_fez"
MAX_QPU_SHOTS=1024
MAX_QPU_CIRCUITS=6

def log(event,**kwargs):
    print(json.dumps(dict(event=event,**kwargs),sort_keys=True),flush=True)

def register_names(t,arm):
    names=["target"]
    if arm=="dephased_inverse":names.append("dephase")
    if t>1:names.append("lower_matches")
    names.append("product_matches")
    if t>1:names.append("measured_lower")
    names.append("measured_product")
    return names

def decode_shots(N,t,arm,rows):
    """Named-register bitstrings as lists of equal length; hardware tolerant."""
    names=register_names(t,arm)
    count=len(rows["target"])
    if not count or set(rows)!=set(names):
        raise ValueError(("Missing or unknown measurement registers",set(rows),set(names)))
    if any(len(rows[name])!=count for name in names):
        raise ValueError("Inconsistent shot counts between classical registers")
    histogram=Counter()
    n_product=0;n_accepted=0;n_flag_errors=0
    measured_target=Counter()
    expected_product=N%(1<<(t+1))
    expected_lower=(N%(1<<t))>>1
    for i in range(count):
        bits={name:int(rows[name][i],2) for name in names}
        valid_product=bits["measured_product"]==expected_product
        valid_lower=(bits.get("measured_lower",expected_lower)==expected_lower)
        if valid_product:n_product+=1
        if bits["product_matches"]!=int(valid_product) or (
            t>1 and bits["lower_matches"]!=int(valid_lower)):
            n_flag_errors+=1
        label=rows["target"][i][::-1]
        if len(label)!=2:raise ValueError(("target width",label))
        measured_target[label]+=1
        if valid_product and valid_lower:
            n_accepted+=1
            histogram[label]+=1
    expected_pairs={"00","11"} if ((N>>t)&1)==0 else {"01","10"}
    if arm=="z":
        ideal_success=sum(histogram.get(p,0) for p in expected_pairs)
    else:
        ideal_success=histogram.get("00",0)
    return dict(event="hardware_witness_outcome",N=N,arithmetic_bit=t,
       arm=arm,shots=count,accepted=n_accepted,
       accepted_fraction=n_accepted/count,
       ideal_acceptance=1/(2**(2*(t-1)+1)),
       product_constraint_hits=n_product,
       herald_error_shots=n_flag_errors,
       accepted_target_histogram=dict(histogram),
       all_target_histogram=dict(measured_target),
       ideal_expected_outcome_fraction=(ideal_success/n_accepted if n_accepted else None),
       ideal_expected_outcome_hits=ideal_success,
       measurement_registers=names,
       note="An accepted shot is conditioned on recorded measurements, NOT an assumed noise-free herald",
       quantum_speedup_claimed=False)

def run_aer(specs,shots):
    backend=AerSimulator(method="matrix_product_state",seed_simulator=20261221)
    circuits=[make(*entry) for entry in specs]
    result=backend.run(transpile(circuits,backend,optimization_level=1),shots=shots).result()
    for i,(N,t,arm) in enumerate(specs):
        raw=result.get_counts(i)
        rows={name:[] for name in register_names(t,arm)}
        for key,n in raw.items():
            tokens=key.split()
            names=register_names(t,arm)
            assert len(tokens)==len(names),(key,names)
            for name,token in zip(names,tokens):
                rows[name].extend([token]*int(n))
        report=decode_shots(N,t,arm,rows)
        if report["herald_error_shots"]!=0:raise AssertionError(report)
        if report["accepted"]<=0:raise AssertionError(report)
        if arm=="bell_inverse" and report["ideal_expected_outcome_fraction"]<0.99:
            raise AssertionError(report)
        if arm=="dephased_inverse" and not 0.32<report["ideal_expected_outcome_fraction"]<0.68:
            raise AssertionError(report)
        log("aer_verified",**{k:v for k,v in report.items() if k!="event"})

def service_for_open_plan():
    from qiskit_ibm_runtime import QiskitRuntimeService
    # Prefer an ephemeral GitHub Actions secret when supplied. Never print it.
    # Local saved credentials remain supported.
    token = os.environ.get("IBM_QUANTUM_API_KEY")
    kwargs = {
        "channel": "ibm_quantum_platform",
        "plans_preference": ["open"],
        "region": "us-east",
    }
    if token:
        kwargs["token"] = token
    return QiskitRuntimeService(**kwargs)

def native_resources(backend,specs):
    from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
    manager=generate_preset_pass_manager(backend=backend,optimization_level=1,
                                          seed_transpiler=8776)
    compiled=[]
    for N,t,arm in specs:
        qc=make(N,t,arm)
        isa=manager.run(qc)
        ops={str(k):int(v) for k,v in isa.count_ops().items()}
        # A fail-closed measurement/control-flow invariant.
        if ops.get("if_else",0)<1:raise RuntimeError("Missing dynamic conditional operation")
        if sum(v for k,v in ops.items() if "measure" in k)<1:
            raise RuntimeError("ISA circuit missing required measurements")
        b=backend.name if isinstance(backend.name,str) else backend.name()
        log("ibm_native_preflight",N=N,t=t,arm=arm,backend=b,
            logical_qubits=qc.num_qubits,isa_width=isa.num_qubits,
            native_depth=isa.depth(),native_ops=ops,
            two_qubit_ops=sum(ops.get(name,0) for name in
                ("cz","cx","ecr","rzz","iswap","swap")),
            conditionals=ops.get("if_else",0),
            real_qpu_submitted=False)
        compiled.append(isa)
    return compiled

def collect_sampler_result(result,specs,shots):
    if len(result)!=len(specs):raise RuntimeError("Unexpected PUB result count")
    for idx,(N,t,arm) in enumerate(specs):
        pub=result[idx]
        names=register_names(t,arm)
        rows={name:getattr(pub.data,name).get_bitstrings() for name in names}
        report=decode_shots(N,t,arm,rows)
        if report["shots"]!=shots:raise RuntimeError("Unexpected received shot count")
        log("hardware_result",**{k:v for k,v in report.items() if k!="event"})

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--mode",choices=("aer","ibm-preflight","ibm-submit"),
        default="aer")
    parser.add_argument("--n",type=int,choices=ALL_N,default=143)
    parser.add_argument("--t",type=int,choices=ALL_T,default=1)
    parser.add_argument("--shots",type=int,default=256)
    parser.add_argument("--arms",nargs="+",choices=ARMS,default=list(ARMS))
    parser.add_argument("--backend",default=DEFAULT_BACKEND)
    args=parser.parse_args()
    if not 128<=args.shots<=4096:raise ValueError("shots must be 128..4096")
    specs=[(args.n,args.t,arm) for arm in dict.fromkeys(args.arms)]
    log("preparation",mode=args.mode,circuits=len(specs),shots=args.shots,
        backend=args.backend,specs=specs,multiplier=os.environ.get("QRR_MULTIPLIER","ripple"),UTC=datetime.now(timezone.utc).isoformat(),
        qpu_approval_required=True)
    if args.mode=="aer":
        run_aer(specs,args.shots)
        return
    service=service_for_open_plan()
    backend=service.backend(args.backend)
    configuration=backend.configuration()
    if configuration.simulator:raise RuntimeError("Hardware backend must not be a simulator")
    if not getattr(configuration,"dynamic_reprate_enabled",True):
        # This field is not available consistently; backend target/ISA
        # compilation remains the decisive compatibility test.
        log("backend_capability_note",detail="dynamic_reprate_enabled is false")
    compiled=native_resources(backend,specs)
    from ibm_runtime_guard import assert_open_plan_submission
    receipt=assert_open_plan_submission(service,backend)
    log("open_plan_receipt",open_plan_verified=receipt["open_plan_verified"],
        backend=receipt["backend"],plan=receipt["plan"])
    if args.mode=="ibm-preflight":
        log("ready_for_qpu",submitted=False,required_opt_in="ALLOW_QPU_SUBMISSION=true")
        return
    if os.environ.get("ALLOW_QPU_SUBMISSION")!="true":
        raise RuntimeError("QPU submission blocked: set ALLOW_QPU_SUBMISSION=true explicitly")
    if args.shots>MAX_QPU_SHOTS or len(specs)>MAX_QPU_CIRCUITS:
        raise RuntimeError("QPU shot/circuit budget limit exceeded")
    from qiskit_ibm_runtime import SamplerV2
    sampler=SamplerV2(mode=backend)
    # CRITICAL: re-check actual ACTIVE instance immediately before submission.
    assert_open_plan_submission(service,backend)
    job=sampler.run(compiled,shots=args.shots)
    log("qpu_job_submitted",job_id=job.job_id(),backend=args.backend,
        shots=args.shots,circuits=len(compiled))
    collect_sampler_result(job.result(),specs,args.shots)

if __name__=="__main__":main()
