#!/usr/bin/env python3
"""Read-only QRR exact-proof benchmark. Run alongside qrr_cython_kernel.pyx."""
import argparse
from array import array
from collections import defaultdict
from pathlib import Path
import random
import statistics
import sys
import time

p = argparse.ArgumentParser()
p.add_argument('--circuit', default='/mnt/compute-swarm-data/k204-cumulative/current.kmx')
p.add_argument('--samples', type=int, default=20)
p.add_argument('--repeats', type=int, default=3)
p.add_argument('--seed', type=int, default=20261130)
a = p.parse_args()
if a.samples < 1 or a.repeats < 1: p.error('samples and repeats must be positive')
from competition.optimizer.autonomous import core
try:
    import pyximport
except ImportError:
    sys.exit('Missing Cython. Install with: python -m pip install Cython')
pyximport.install(language_level=3, build_dir=str(Path.home() / '.cache' / 'qrr-cython-benchmark'))
from competition.optimizer.research import qrr_cython_kernel as kernel

OP = {'X':1,'CX':2,'CCX':3,'SWAP':4,'CSWAP':5,'Z':6,'CZ':6,'CCZ':6,'S':6,'S_DAG':6,'T':6,'T_DAG':6,'Z_POW':7}
MASK = (1 << 64)-1

def encoded(gates, wires):
    ix = {q:i for i,q in enumerate(wires)}
    ops, qa, qb, qc = (array('i') for _ in range(4))
    hi, lo = array('Q'), array('Q')
    for gate in gates:
        if gate.op not in OP: raise ValueError(gate.op)
        q = [ix[x] for x in gate.q]
        q += [-1] * (3-len(q))
        ops.append(OP[gate.op]); qa.append(q[0]); qb.append(q[1]); qc.append(q[2])
        ticks = (core.phase_ticks(gate) if gate.op in core.PHASE or gate.op == 'Z_POW' else 0) % core.TURN
        hi.append(ticks >> 64); lo.append(ticks & MASK)
    return ops,qa,qb,qc,hi,lo

def cy_sig(gates, wires):
    return kernel.signature(*encoded(gates, wires),len(wires))

def check(before, after):
    wires = sorted({q for g in before+after for q in g.q})
    if len(wires)>10: return
    py0 = core.signature(before,wires); py1 = core.signature(after,wires)
    cy0 = cy_sig(before,wires); cy1 = cy_sig(after,wires)
    if py0 != cy0 or py1 != cy1 or (py0 == py1) != (cy0 == cy1):
        raise AssertionError(f'MISMATCH width={len(wires)} before={before} after={after}')

rng = random.Random(a.seed)
ops = ['X','CX','CCX','SWAP','CSWAP','Z','CZ','CCZ','S','S_DAG','T','T_DAG','Z_POW']
checks=0
for width in range(1,11):
    available = [x for x in ops if (3 if x in ('CCX','CSWAP','CCZ') else 2 if x in ('CX','SWAP','CZ') else 1)<=width]
    for _ in range(20):
        gates=[]
        for _ in range(rng.randrange(1,20)):
            op=rng.choice(available)
            n=3 if op in ('CCX','CSWAP','CCZ') else 2 if op in ('CX','SWAP','CZ') else 1
            q=tuple(rng.sample(range(width),n))
            angle=rng.randrange(core.TURN) if op=='Z_POW' else None
            gates.append(core.Gate(op,q,angle))
        check(gates,gates); checks+=1
        q=rng.randrange(width)
        check(gates,gates+[core.Gate('X',(q,)),core.Gate('X',(q,))]); checks+=1
        check(gates,gates+[core.Gate('X',(q,))]); checks+=1
print(f'Correctness: PASS ({checks} paired comparisons, full state and 128-bit phase signatures)')

path=Path(a.circuit)
if not path.is_file(): sys.exit(f'Circuit missing: {path}')
g=[core.parse(line) for line in path.read_text().splitlines()]
by_width=defaultdict(list)
for i in range(len(g)):
    block=[]; wires=set()
    for gate in g[i:i+32]:
        if gate is None or len(wires|set(gate.q))>10: break
        block.append(gate); wires.update(gate.q)
        if len(block)>=4 and len(by_width[len(wires)])<a.samples:
            by_width[len(wires)].append(block.copy())
print('width  count  python_ms  cython_ms  speedup')
for width in sorted(by_width):
    if width<3: continue
    blocks=by_width[width]
    prepared=[]
    for b in blocks:
        wires=sorted({q for gate in b for q in gate.q})
        check(b,b)
        prepared.append((b,wires,encoded(b,wires)))
    py_times=[]; cy_times=[]
    for _ in range(a.repeats):
        t=time.perf_counter()
        py=[core.signature(b,w) for b,w,_ in prepared]
        py_times.append(time.perf_counter()-t)
        t=time.perf_counter()
        cy=[kernel.signature(*enc,len(w)) for _,w,enc in prepared]
        cy_times.append(time.perf_counter()-t)
        assert py==cy
    pms=statistics.median(py_times)*1000/len(blocks)
    cms=statistics.median(cy_times)*1000/len(blocks)
    print(f'{width:>5} {len(blocks):>6} {pms:>10.4f} {cms:>10.4f} {pms/cms:>7.2f}x')
print('NOTE: Kernel-only timings exclude gate encoding, proof reference hashing and candidate generation.')
