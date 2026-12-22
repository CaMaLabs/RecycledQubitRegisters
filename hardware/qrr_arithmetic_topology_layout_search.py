#!/usr/bin/env python3
"""Topology/calibration-aware placement search for QRR arithmetic-CHSH circuits.

Directly reuses QRR's topology optimization principle: multiple placements
and transpiler seeds, rank real target CZ edges plus readout calibration,
retain original circuit semantics, avoid additional QPU shots.

This is a *predictive error proxy*, NOT a measured fidelity improvement.
All candidates compile against the authenticated IBM backend TARGET.
No SamplerV2 instantiated, no quantum hardware job submitted.
"""
from __future__ import annotations
import argparse,json,math,statistics
from datetime import datetime,timezone
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qrr_optimized_partial_projection_chsh import make as coherent
from qrr_chsh_matched_separable_control import make_dephased
from qrr_ibm_conditional_projection_pilot import service_for_open_plan
from ibm_runtime_guard import assert_open_plan_submission

SETTINGS=((0,0),(0,1),(1,0),(1,1))
def neglog_error(error,default):
    v=default if error is None else float(error)
    return -math.log1p(-min(max(v,0),0.99))

def property_error(backend,gate,phys):
    try:
        prop=backend.target[gate].get(tuple(phys))
        return None if prop is None else prop.error
    except (KeyError,TypeError,AttributeError):return None

def score(backend,compiled):
    cost=0;missing=0;gate_counts={}
    for inst in compiled.data:
        op=inst.operation.name
        phys=tuple(compiled.find_bit(q).index for q in inst.qubits)
        gate_counts[op]=gate_counts.get(op,0)+1
        if op=="cz":
            err=property_error(backend,"cz",phys)
            missing+=int(err is None)
            cost+=neglog_error(err,0.03)
        elif op in ("measure","measure_2"):
            err=property_error(backend,op,phys)
            if err is None:err=property_error(backend,"measure",phys)
            missing+=int(err is None)
            cost+=neglog_error(err,0.03)
        elif op in ("sx","x"):
            cost+=neglog_error(property_error(backend,op,phys),0.002)
    # Also include depth to penalize dephasing when durations unavailable.
    return dict(cost=cost,missing_calibrations=missing,
                cz=int(gate_counts.get("cz",0)),
                measure=int(gate_counts.get("measure",0)),
                depth=int(compiled.depth()),
                proxy_success=math.exp(-cost),
                operations=gate_counts)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--n",type=int,choices=(143,209),required=True)
    p.add_argument("--state",choices=("coherent","separable"),default="coherent")
    p.add_argument("--seeds",default="8776,2026,9401,3141,19,37")
    p.add_argument("--levels",default="1,3")
    p.add_argument("--backend",default="ibm_fez")
    a=p.parse_args()
    seeds=[int(x) for x in a.seeds.split(",")]
    levels=[int(x) for x in a.levels.split(",")]
    if not seeds or len(seeds)>12 or not levels or any(l not in (1,2,3) for l in levels):
        raise ValueError("Invalid bounded transpiler sweep")
    service=service_for_open_plan()
    backend=service.backend(a.backend)
    receipt=assert_open_plan_submission(service,backend)
    if not receipt["open_plan_verified"]:raise RuntimeError("No Open Plan")
    make=coherent if a.state=="coherent" else make_dephased
    logical=[make(a.n,x,y) for x,y in SETTINGS]
    rows=[]
    for level in levels:
        for seed in seeds:
            manager=generate_preset_pass_manager(
                backend=backend,optimization_level=level,seed_transpiler=seed)
            for (x,y),qc in zip(SETTINGS,logical):
                isa=manager.run(qc)
                stats=score(backend,isa)
                if stats["operations"].get("if_else")!=2:
                    raise RuntimeError(("Dynamic semantics lost",level,seed,x,y))
                row=dict(event="qrr_topology_compile",N=a.n,
                  state=a.state,setting=f"{x}{y}",level=level,seed=seed,
                  logical_qubits=qc.num_qubits,physical_width=isa.num_qubits,
                  **stats)
                print(json.dumps(row,sort_keys=True),flush=True)
                rows.append(row)
    selected={}
    for x,y in SETTINGS:
        setting=f"{x}{y}"
        pool=[r for r in rows if r["setting"]==setting]
        best=min(pool,key=lambda r:(r["cost"],r["depth"],r["cz"]))
        baseline=next(r for r in pool if r["seed"]==8776 and r["level"]==1)
        selected[setting]=dict(best=dict(seed=best["seed"],level=best["level"],
            cz=best["cz"],depth=best["depth"],cost=best["cost"],
            proxy_success=best["proxy_success"]),
            baseline=dict(cz=baseline["cz"],depth=baseline["depth"],
            cost=baseline["cost"],proxy_success=baseline["proxy_success"]),
            error_proxy_improvement=baseline["cost"]-best["cost"])
    print(json.dumps(dict(event="qrr_topology_selection",N=a.n,state=a.state,
         backend=a.backend,Open_Plan_verified=True,
         candidates_per_setting=len(seeds)*len(levels),
         settings=selected,
         physical_hardware_jobs=0,
         measurement_fidelity_gain_demonstrated=False,
         purpose="QRR calibration/topology placement search for future matched real-QPU comparison",
         utc=datetime.now(timezone.utc).isoformat()),sort_keys=True),flush=True)

if __name__=="__main__":main()
