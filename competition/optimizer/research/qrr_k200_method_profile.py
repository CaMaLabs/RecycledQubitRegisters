"""K200 plugin-level search profiler: fixed windows, exact proposal audit, no checkpoint writes."""
import argparse
from collections import Counter
import json
from pathlib import Path
import time

from competition.optimizer.research import invsqrt_cumulative_campaign_k200 as k200
from competition.optimizer.autonomous.core import cost, parse, prove, sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--out',type=Path,default=Path('/tmp/qrr-k200-profile'))
    p.add_argument('--windows',type=int,default=1000)
    p.add_argument('--max-wires',type=int,default=8)
    p.add_argument('--seed',type=int,default=0)
    p.add_argument('--proof-backend',choices=('python','cython'),default='cython')
    p.add_argument('--methods',default=','.join(k200.METHODS))
    a=p.parse_args()
    if a.windows<1 or not 2<=a.max_wires<=10:p.error('invalid limits')
    methods=tuple(x.strip() for x in a.methods.split(','))
    if not methods or any(m not in k200.METHODS for m in methods):p.error('unknown method')
    raw=a.source.read_bytes()
    if sha(raw)!=k200.PIN:p.error('source is not the pinned K200 baseline')
    if a.source.resolve().is_relative_to(a.out.resolve()):p.error('output contains source')
    lines=raw.decode().splitlines(keepends=True)
    stats={m:Counter() for m in methods}
    samples={m:[] for m in methods}
    scanned=0
    started=time.perf_counter()
    for start,stop,gates in k200.regions(lines,32,8,a.max_wires):
        if scanned>=a.windows:break
        scanned+=1
        old_cost=cost(gates)
        for method in methods:
            s=stats[method]
            s['calls']+=1
            t0=time.perf_counter_ns()
            try:
                proposal=k200.PLUGINS[method](gates,dict(k200.BUDGET,span=32),a.seed+start)
                s['plugin_ns']+=time.perf_counter_ns()-t0
                if proposal is None:continue
                s['proposals']+=1
                new_cost=cost(proposal.gates)
                if new_cost>=old_cost:
                    s['non_improving']+=1
                    continue
                s['cost_improving']+=1
                t1=time.perf_counter_ns()
                proof=prove(gates,proposal.gates,a.max_wires,backend=a.proof_backend)
                s['proof_ns']+=time.perf_counter_ns()-t1
                s['proof_'+proof['status']]+=1
                if proof['status']=='EXACT':
                    replacement=[g.text() for g in proposal.gates]
                    if replacement!=lines[start:stop]:
                        s['accepted']+=1
                        if len(samples[method])<5:
                            samples[method].append({'start':start,'stop':stop,'before_cost':old_cost,
                                                    'after_cost':new_cost,'detail':proposal.detail})
            except Exception as exc:
                s['errors']+=1
                if len(samples[method])<5:samples[method].append({'start':start,'error':repr(exc)})
                # Profiling should surface unexpected failures, not silently hide them.
    elapsed=time.perf_counter()-started
    rows=[]
    for method in methods:
        s=stats[method]
        row={'method':method,'calls':s['calls'],'plugin_seconds':round(s['plugin_ns']/1e9,6),
             'proof_seconds':round(s['proof_ns']/1e9,6),
             'proposals':s['proposals'],'cost_improving':s['cost_improving'],
             'proof_exact':s['proof_EXACT'],'proof_rejected':s['proof_REJECTED'],
             'accepted':s['accepted'],'errors':s['errors'],
             'proposal_per_1000_calls':round(1000*s['proposals']/max(1,s['calls']),3),
             'samples':samples[method]}
        rows.append(row)
    rows.sort(key=lambda r:r['plugin_seconds'],reverse=True)
    report={'source_sha256':sha(raw),'windows':scanned,'elapsed_seconds':elapsed,
            'backend':a.proof_backend,'rows':rows,
            'note':'Each plugin evaluated on same immutable windows; accepted counts are independent opportunities, not cumulative rewrites; no official verifier.'}
    a.out.mkdir(parents=True,exist_ok=True)
    dest=a.out/'profile.json'
    dest.write_text(json.dumps(report,indent=2,default=str)+'\n')
    for row in rows:
        print('K200_PROFILE',json.dumps({k:v for k,v in row.items() if k!='samples'}),flush=True)
    print('K200_PROFILE_SUMMARY',json.dumps({'path':str(dest),'windows':scanned,
          'elapsed_seconds':round(elapsed,3),'total_plugin_calls':sum(r['calls'] for r in rows),
          'total_proposals':sum(r['proposals'] for r in rows),
          'total_accepted_opportunities':sum(r['accepted'] for r in rows)}),flush=True)


if __name__=='__main__':main()
