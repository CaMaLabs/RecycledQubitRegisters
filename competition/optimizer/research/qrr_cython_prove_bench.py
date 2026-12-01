#!/usr/bin/env python3
"""Differential and end-to-end proof benchmark. Read-only."""
import argparse
from collections import defaultdict
from pathlib import Path
import random
import statistics
import time
from competition.optimizer.autonomous import core

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--circuit',default='/mnt/compute-swarm-data/k204-cumulative/current.kmx')
    ap.add_argument('--samples',type=int,default=20)
    ap.add_argument('--repeats',type=int,default=3)
    args=ap.parse_args()
    if args.samples<1 or args.repeats<1: ap.error('samples/repeats must be positive')
    rng=random.Random(20261130)
    ops=['X','CX','CCX','SWAP','CSWAP','Z','CZ','CCZ','S','S_DAG','T','T_DAG','Z_POW']
    comparisons=0
    for width in range(1,11):
        eligible=[op for op in ops if (3 if op in ('CCX','CSWAP','CCZ') else 2 if op in ('CX','SWAP','CZ') else 1)<=width]
        for _ in range(20):
            gates=[]
            for _ in range(rng.randint(1,20)):
                op=rng.choice(eligible)
                n=3 if op in ('CCX','CSWAP','CCZ') else 2 if op in ('CX','SWAP','CZ') else 1
                q=tuple(rng.sample(range(width),n))
                gates.append(core.Gate(op,q,rng.randrange(core.TURN) if op=='Z_POW' else None))
            q=rng.randrange(width)
            for after in (gates,gates+[core.Gate('X',(q,)),core.Gate('X',(q,))],gates+[core.Gate('X',(q,))]):
                py=core.prove(gates,after,backend='python')
                cy=core.prove(gates,after,backend='cython')
                assert py==cy, (width,py,cy)
                comparisons+=1
    print('Differential proofs: PASS',comparisons,flush=True)
    path=Path(args.circuit)
    if not path.is_file(): raise SystemExit(f'Circuit missing: {path}')
    gates=[core.parse(x) for x in path.read_text().splitlines()]
    by_width=defaultdict(list)
    for i in range(len(gates)):
        block=[];wires=set()
        for gate in gates[i:i+32]:
            if gate is None or len(wires|set(gate.q))>10: break
            block.append(gate);wires.update(gate.q)
            if len(block)>=4 and len(by_width[len(wires)])<args.samples:
                by_width[len(wires)].append(block.copy())
    print('width count python_ms cython_ms speedup',flush=True)
    for width in sorted(by_width):
        if width<3:continue
        blocks=by_width[width]
        for block in blocks:
            assert core.prove(block,block,backend='python')==core.prove(block,block,backend='cython')
        timings={}
        for backend in ('python','cython'):
            values=[]
            for _ in range(args.repeats):
                t=time.perf_counter()
                for block in blocks:
                    result=core.prove(block,block,backend=backend)
                    assert result['status']=='EXACT'
                values.append((time.perf_counter()-t)*1000/len(blocks))
            timings[backend]=statistics.median(values)
        py=timings['python'];cy=timings['cython']
        print(f'{width:>5} {len(blocks):>5} {py:>9.4f} {cy:>9.4f} {py/cy:>7.2f}x',flush=True)
    print('NOTE: Complete local prove() includes encoding, two signatures, and reference hashing. Official verifier and candidate generation excluded.')

if __name__=='__main__':main()
