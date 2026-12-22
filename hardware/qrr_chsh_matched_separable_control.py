#!/usr/bin/env python3
"""Matched separable control for conditional arithmetic CHSH.

Start from the EXACT same N143/N209 3-bit ANF arithmetic state and recorded
product/lower-bit conditions as qrr_optimized_partial_projection_chsh.make().
After these condition measurements, deliberately measure Alice's remaining
target qubit in the computational basis (Z), thereby breaking off-diagonal
coherence and leaving a separable mixture. Then perform the same CHSH basis
rotations and measurement pairs.

Ideal coherent S=2sqrt(2). Ideal dephased S=sqrt(2). The dephasing is a
mid-circuit measurement, not classical offline post-selection. Its outcome
is NOT used in the acceptance criteria.

This is a control of the coherence/entanglement witness, not factoring.
"""
from __future__ import annotations
import argparse,json,math
from qiskit import ClassicalRegister,QuantumCircuit,transpile
from qiskit_aer import AerSimulator
from qiskit.circuit import CircuitInstruction,Measure
from qrr_optimized_partial_projection_chsh import (
    make as coherent_make,SETTINGS,decode_rows,evaluate)
from qrr_optimized_partial_projection_anf import WIDTHS

def make_dephased(N,a,b):
    qc=coherent_make(N,a,b)
    pb,qb=WIDTHS[N]
    alice=qc.qregs[0][1]
    # Insert a real Z measurement before the first CHSH basis rotation.
    insertion=next(i for i,ins in enumerate(qc.data)
                   if ins.operation.name=="ry")
    dephase=ClassicalRegister(1,"dephase")
    qc.add_register(dephase)
    qc.data.insert(insertion,CircuitInstruction(Measure(),(alice,),(dephase[0],)))
    qc.name=f"chsh_sepctrl_N{N}_{a}{b}"
    return qc

def run(N,shots):
    backend=AerSimulator(method="matrix_product_state",seed_simulator=20261222)
    circuits=[make_dephased(N,a,b) for a,b in SETTINGS]
    for (a,b),qc in zip(SETTINGS,circuits):
        print(json.dumps(dict(event="separable_control_resources",N=N,
            setting=f"{a}{b}",logical_qubits=qc.num_qubits,
            depth=qc.depth(),ops=dict(qc.count_ops()))),flush=True)
    results=backend.run(transpile(circuits,backend,optimization_level=1),
                        shots=shots).result()
    records=[]
    for i,(a,b) in enumerate(SETTINGS):
        # Ignore the dephasing measurement outcome intentionally.
        rows={name:[] for name in ("target","lower_matches",
          "product_matches","measured_lower","measured_product")}
        for raw,count in results.get_counts(i).items():
            parts=raw.split()
            assert len(parts)==6,(raw,parts)
            # Reverse register-printing order starts with added 'dephase'.
            dephase,*others=parts
            for name,part in zip(rows,others):
                rows[name].extend([part]*int(count))
        report=decode_rows(rows,N,a,b)
        assert report["herald_errors"]==0,report
        records.append(report)
        print(json.dumps(dict(report,event="separable_control_setting"),sort_keys=True),flush=True)
    agg=evaluate(records)
    assert 1.2<agg["S"]<1.65,agg
    print(json.dumps(dict(agg,event="separable_control_aggregate"),
          sort_keys=True),flush=True)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--n",type=int,choices=(143,209),required=True)
    parser.add_argument("--shots",type=int,default=8192)
    args=parser.parse_args()
    run(args.n,args.shots)
