"""K200 single-pass compatible rewrite selection with stage timing.

Immutable pinned source, exact local proofs, non-overlapping edits, candidate
written only to --out. This is not official Kaggle verification.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import time

from competition.optimizer.research import invsqrt_cumulative_campaign_k200 as k200
from competition.optimizer.autonomous.core import cost, prove, sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--out',type=Path,default=Path('/tmp/qrr-k200-compatible'))
    p.add_argument('--windows',type=int,default=1000)
    p.add_argument('--max-wires',type=int,default=8)
    p.add_argument('--seed',type=int,default=0)
    p.add_argument('--backend',choices=('python','cython'),default='cython')
    p.add_argument('--methods',default=','.join(k200.METHODS))
    a=p.parse_args()
    if a.windows<1 or not 2<=a.max_wires<=10:p.error('invalid limits')
    methods=tuple(x.strip() for x in a.methods.split(','))
    if not methods or any(m not in k200.METHODS for m in methods):p.error('unknown method')
    raw=a.source.read_bytes()
    if sha(raw)!=k200.PIN:p.error('source is not pinned K200 baseline')
    if a.source.resolve().is_relative_to(a.out.resolve()):p.error('output contains source')
    lines=raw.decode().splitlines(keepends=True)
    times=Counter()
    stats={m:Counter() for m in methods}
    accepted=[]
    selected=[]
    selected_until=-1
    total_start=time.perf_counter()
    iterator=k200.regions(lines,32,8,a.max_wires)
    for n in range(a.windows):
        t=time.perf_counter_ns()
        region=next(iterator,None)
        times['region_ns']+=time.perf_counter_ns()-t
        if region is None:break
        start,stop,gates=region
        if start<selected_until:
            times['overlap_skips']+=1
            continue
        old=cost(gates)
        winner=None
        for method in methods:
            s=stats[method]
            s['calls']+=1
            t=time.perf_counter_ns()
            try:
                proposal=k200.PLUGINS[method](gates,dict(k200.BUDGET,span=32),a.seed+start)
            except (ValueError,KeyError,IndexError,TypeError,OverflowError) as exc:
                s['errors']+=1
                proposal=None
            finally:
                duration=time.perf_counter_ns()-t
                s['plugin_ns']+=duration
                times['plugin_ns']+=duration
            if proposal is None:continue
            s['proposals']+=1
            new=cost(proposal.gates)
            if new>=old:continue
            s['cost_improving']+=1
            t=time.perf_counter_ns()
            try:
                proof=prove(gates,proposal.gates,a.max_wires,backend=a.backend)
            finally:
                duration=time.perf_counter_ns()-t
                s['proof_ns']+=duration
                times['proof_ns']+=duration
            s['proof_'+proof['status']]+=1
            if proof['status']!='EXACT':continue
            replacement=[g.text() for g in proposal.gates]
            if replacement==lines[start:stop]:continue
            s['exact_opportunities']+=1
            record={'start':start,'stop':stop,'method':method,
                    'before_cost':old,'after_cost':new,
                    'detail':proposal.detail}
            accepted.append(record)
            # Prefer minimum lexicographic local cost among methods for this region.
            if winner is None or new<winner[0]:
                winner=(new,replacement,record)
        if winner is not None:
            _,replacement,record=winner
            selected.append((start,stop,replacement,record))
            selected_until=stop
    times['elapsed_seconds']=time.perf_counter()-total_start
    # Reverse-order splicing keeps original offsets valid.
    updated=list(lines)
    for start,stop,replacement,_ in reversed(selected):
        updated[start:stop]=replacement
    child=''.join(updated).encode()
    a.out.mkdir(parents=True,exist_ok=True)
    candidate=a.out/'candidate.kmx'
    candidate.write_bytes(child)
    rows=[]
    for method in methods:
        s=stats[method]
        rows.append({'method':method,'calls':s['calls'],'proposals':s['proposals'],
                     'cost_improving':s['cost_improving'],
                     'exact_opportunities':s['exact_opportunities'],
                     'proof_rejected':s['proof_REJECTED'],'errors':s['errors'],
                     'plugin_seconds':round(s['plugin_ns']/1e9,6),
                     'proof_seconds':round(s['proof_ns']/1e9,6)})
    rows.sort(key=lambda r:r['plugin_seconds']+r['proof_seconds'],reverse=True)
    report={'source_sha256':sha(raw),'candidate_sha256':sha(child),
            'source_lines':len(lines),'candidate_lines':len(updated),
            'selected_rewrites':len(selected),'exact_opportunities':len(accepted),
            'timing':{'elapsed_seconds':round(times['elapsed_seconds'],6),
                      'region_seconds':round(times['region_ns']/1e9,6),
                      'plugin_seconds':round(times['plugin_ns']/1e9,6),
                      'proof_seconds':round(times['proof_ns']/1e9,6),
                      'other_seconds':round(times['elapsed_seconds']-
                          (times['region_ns']+times['plugin_ns']+times['proof_ns'])/1e9,6),
                      'overlap_skips':times['overlap_skips']},
            'methods':rows,'rewrites':[record for _,_,_,record in selected],
            'caveat':'Disjoint local exact rewrites; no official verifier or score. Source remains unchanged.'}
    (a.out/'report.json').write_text(json.dumps(report,indent=2,default=str)+'\n')
    print('K200_COMPATIBLE_TIMING',json.dumps(report['timing']),flush=True)
    for row in rows:print('K200_COMPATIBLE_METHOD',json.dumps(row),flush=True)
    print('K200_COMPATIBLE_SUMMARY',json.dumps({k:report[k] for k in
          ('source_sha256','candidate_sha256','source_lines','candidate_lines',
           'selected_rewrites','exact_opportunities')}),flush=True)
    print('K200_COMPATIBLE_OUTPUT',str(a.out/'report.json'),flush=True)


if __name__=='__main__':main()
