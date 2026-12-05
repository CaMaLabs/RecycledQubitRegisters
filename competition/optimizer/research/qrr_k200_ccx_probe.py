"""Profile exact CCX-reducing rewrites on pinned K200; never mutate source."""
import argparse
from collections import Counter
import json
from pathlib import Path
import time
from competition.optimizer.research import invsqrt_cumulative_campaign_k200 as k
from competition.optimizer.autonomous.core import cost, prove, sha

def counts(gates):
    return Counter(g.op.upper() for g in gates)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--out',type=Path,default=Path('/tmp/qrr-k200-ccx'))
    p.add_argument('--windows',type=int,default=5000)
    p.add_argument('--span',type=int,default=48)
    p.add_argument('--stride',type=int,default=4)
    p.add_argument('--max-wires',type=int,default=8)
    p.add_argument('--backend',choices=['cython','python'],default='cython')
    p.add_argument('--methods',default=','.join(k.METHODS))
    a=p.parse_args()
    if a.windows<1 or a.span<2 or a.stride<1 or not 2<=a.max_wires<=10:p.error('invalid limits')
    methods=tuple(x.strip() for x in a.methods.split(','))
    if any(m not in k.METHODS for m in methods):p.error('unknown method')
    if not a.source.is_file():p.error('source must be a file')
    raw=a.source.read_bytes()
    if sha(raw)!=k.PIN:p.error('not pinned K200 source')
    lines=raw.decode().splitlines(keepends=True)
    stats={m:Counter() for m in methods}
    hits=[]
    scanned=eligible=0
    started=time.perf_counter()
    for start,stop,gates in k.regions(lines,a.span,a.stride,a.max_wires):
        if scanned>=a.windows:break
        scanned+=1
        before=counts(gates)
        if not before['CCX']:continue
        eligible+=1
        for m in methods:
            s=stats[m];s['calls']+=1
            t=time.perf_counter_ns()
            try:
                proposal=k.PLUGINS[m](gates,dict(k.BUDGET,span=a.span),start)
            except (ValueError,KeyError,IndexError,TypeError,OverflowError):
                s['errors']+=1;continue
            finally:s['plugin_ns']+=time.perf_counter_ns()-t
            if proposal is None:continue
            s['proposals']+=1
            after=counts(proposal.gates)
            delta=before['CCX']-after['CCX']
            if delta<=0:continue
            s['ccx_reducing_proposals']+=1
            if cost(proposal.gates)>=cost(gates):
                s['cost_rejected']+=1
                continue
            t=time.perf_counter_ns()
            try:proof=prove(gates,proposal.gates,a.max_wires,backend=a.backend)
            finally:s['proof_ns']+=time.perf_counter_ns()-t
            if proof['status']!='EXACT':
                s['proof_rejected']+=1;continue
            s['exact_ccx_reductions']+=1
            hits.append({'method':m,'start':start,'stop':stop,
                         'ccx_removed':delta,'cx_delta':before['CX']-after['CX'],
                         'before_cost':cost(gates),'after_cost':cost(proposal.gates),
                         'detail':proposal.detail})
            print('K200_CCX_HIT',json.dumps(hits[-1],default=str),flush=True)
    rows=[]
    for m,s in stats.items():
        rows.append({'method':m,**{key:s[key] for key in
            ('calls','proposals','ccx_reducing_proposals','cost_rejected',
             'exact_ccx_reductions','proof_rejected','errors')},
            'plugin_seconds':round(s['plugin_ns']/1e9,6),
            'proof_seconds':round(s['proof_ns']/1e9,6)})
    rows.sort(key=lambda x:(-x['exact_ccx_reductions'],-x['ccx_reducing_proposals'],x['plugin_seconds']))
    report={'source_sha256':sha(raw),'scanned_windows':scanned,
            'ccx_windows':eligible,'exact_ccx_reductions':len(hits),
            'elapsed_seconds':round(time.perf_counter()-started,3),
            'methods':rows,'hits':hits,
            'note':'Diagnostic only; local exact proof is not official verification.'}
    a.out.mkdir(parents=True,exist_ok=True)
    (a.out/'report.json').write_text(json.dumps(report,indent=2,default=str)+'\n')
    print('K200_CCX_SUMMARY',json.dumps({k:v for k,v in report.items() if k not in ('methods','hits')}),flush=True)
    for row in rows:print('K200_CCX_METHOD',json.dumps(row),flush=True)
    print('K200_CCX_REPORT',str(a.out/'report.json'),flush=True)

if __name__=='__main__':main()
