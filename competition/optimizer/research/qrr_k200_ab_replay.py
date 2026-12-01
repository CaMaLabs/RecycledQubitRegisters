"""Controlled K200 search replay, Python vs Cython; never writes circuit checkpoints.

Uses the actual K200 regions, methods, budgets and find_rewrite implementation.
Fixed search windows/seed, separate passes, and per-backend instrumentation.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import time
from competition.optimizer.research import invsqrt_cumulative_campaign_k200 as k200
from competition.optimizer.autonomous import core

def run(lines, backend, windows, max_wires, methods, seed):
    counters=Counter()
    original_prove=k200.prove
    originals={m:k200.PLUGINS[m] for m in methods}
    def proof(before,after,limit):
        counters['proof_attempts']+=1
        result=core.prove(before,after,limit,backend=backend)
        counters['proof_'+result['status']]+=1
        return result
    def wrap(method,fn):
        def invoke(*args,**kwargs):
            counters['plugin_calls']+=1
            result=fn(*args,**kwargs)
            if result is not None:counters['proposals']+=1
            return result
        return invoke
    try:
        k200.prove=proof
        for method in methods:k200.PLUGINS[method]=wrap(method,originals[method])
        started=time.perf_counter()
        candidate, detail=k200.find_rewrite(lines,methods,32,8,max_wires,windows,
                                              time.monotonic()+3600,seed)
        elapsed=time.perf_counter()-started
    finally:
        k200.prove=original_prove
        for method,fn in originals.items():k200.PLUGINS[method]=fn
    return {'backend':backend,'seconds':elapsed,'windows_scanned':detail['windows_scanned'],
            'plugin_calls':counters['plugin_calls'],'proposals':counters['proposals'],
            'proof_attempts':counters['proof_attempts'],
            'proof_exact':counters['proof_EXACT'],'proof_rejected':counters['proof_REJECTED'],
            'accepted_rewrites':int(candidate is not None),
            'candidate_sha256':hashlib.sha256(''.join(candidate).encode()).hexdigest() if candidate else None,
            'method':detail.get('method'),'final_cost':None,
            'stop_reason':'first_accepted_rewrite' if candidate else 'scan_exhausted_or_window_limit'}

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--windows',type=int,default=250)
    p.add_argument('--max-wires',type=int,default=8)
    p.add_argument('--seed',type=int,default=0)
    p.add_argument('--repeats',type=int,default=2)
    p.add_argument('--out',type=Path,default=Path('/mnt/compute-swarm-data/qrr-k200-ab'))
    a=p.parse_args()
    if a.windows<1 or a.repeats<1 or not 2<=a.max_wires<=10:p.error('invalid limits')
    raw=a.source.read_bytes()
    if core.sha(raw)!=k200.PIN:p.error('K200 source SHA mismatch; supply original pinned baseline, not K204')
    if a.out.resolve()==a.source.resolve() or a.source.resolve().is_relative_to(a.out.resolve()):
        p.error('output must not contain source')
    lines=raw.decode().splitlines(keepends=True)
    a.out.mkdir(parents=True,exist_ok=True)
    results=[]
    for iteration in range(a.repeats):
        for backend in (('python','cython') if iteration%2==0 else ('cython','python')):
            result=run(lines,backend,a.windows,a.max_wires,k200.METHODS,a.seed)
            result['iteration']=iteration
            results.append(result)
            print('K200_AB_RUN',json.dumps(result,sort_keys=True),flush=True)
    for iteration in range(a.repeats):
        pair=[r for r in results if r['iteration']==iteration]
        py=next(r for r in pair if r['backend']=='python')
        cy=next(r for r in pair if r['backend']=='cython')
        for key in ('windows_scanned','plugin_calls','proposals','proof_attempts',
                    'proof_exact','proof_rejected','accepted_rewrites','candidate_sha256','method'):
            if py[key]!=cy[key]:
                raise AssertionError(f'backend divergence iteration={iteration} key={key}: {py[key]} != {cy[key]}')
    output={'source_sha256':core.sha(raw),'settings':{'windows':a.windows,'max_wires':a.max_wires,
            'seed':a.seed,'repeats':a.repeats,'methods':k200.METHODS},
            'results':results,'equivalent_search_outcomes':True,
            'note':'Stops at first accepted rewrite; measures real K200 search through fixed windows. No official verification.'}
    dest=a.out/'summary.json'
    dest.write_text(json.dumps(output,indent=2)+'\n')
    print('K200_AB_SUMMARY',json.dumps({'path':str(dest),'equivalent_search_outcomes':True,
          'runs':len(results)}),flush=True)

if __name__=='__main__':main()
