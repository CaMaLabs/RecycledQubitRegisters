"""Targeted exact CCX factoring, preserving all dirty ancilla states.

Find a four-gate identity:
 CX(b,c); CCX(a,c,t); CX(b,c); CCX(a,b,t) == CCX(a,c,t)
(and reversed order). Search is deliberately conservative: contiguous gates,
no speculative commutations or additional workspace.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from competition.optimizer.autonomous.core import Gate, cost, parse, prove, sha
from competition.optimizer.research.invsqrt_historical_supervisor import PIN

def rewrite(g):
    if len(g)!=4:return None
    for reverse in (False,True):
        h=list(reversed(g)) if reverse else g
        x,y,z,w=h
        if x.op!='CX' or z!=x or y.op!='CCX' or w.op!='CCX':continue
        b,c=x.q
        a,t=y.q[0],y.q[2]
        if c not in y.q[:2] or b not in w.q[:2]:continue
        common=set(y.q[:2])&set(w.q[:2])
        if len(common)!=1:continue
        a=next(iter(common))
        if set(y.q[:2])!={a,c} or set(w.q[:2])!={a,b}:continue
        if y.q[2]!=w.q[2] or len({a,b,c,t})!=4:continue
        return [Gate('CCX',tuple(sorted((a,c)))+(t,))]
    return None

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--out',type=Path,default=Path('/tmp/qrr-k200-ccx-factor'))
    p.add_argument('--backend',choices=['python','cython'],default='cython')
    p.add_argument('--allow-nonbaseline',action='store_true',help='Explicitly allow another source')
    a=p.parse_args()
    if not a.source.is_file():p.error('source must be a file')
    raw=a.source.read_bytes()
    if not a.allow_nonbaseline and sha(raw)!=PIN:p.error('source SHA is not pinned K200')
    lines=raw.decode().splitlines(keepends=True)
    out=[];events=[];i=0;windows=0
    while i<len(lines):
        if i+4<=len(lines):
            gates=[parse(x) for x in lines[i:i+4]]
            if all(g is not None for g in gates):
                windows+=1
                candidate=rewrite(gates)
                if candidate is not None and cost(candidate)<cost(gates):
                    proof=prove(gates,candidate,8,backend=a.backend)
                    if proof['status']=='EXACT':
                        events.append({'line':i,'before':[g.text().strip() for g in gates],
                                       'after':[g.text().strip() for g in candidate],
                                       'proof':proof['status']})
                        out.extend(g.text() for g in candidate)
                        i+=4;continue
        out.append(lines[i]);i+=1
    child=''.join(out).encode()
    a.out.mkdir(parents=True,exist_ok=True)
    (a.out/'candidate.kmx').write_bytes(child)
    report={'source_sha256':sha(raw),'candidate_sha256':sha(child),
            'windows_checked':windows,'ccx_eliminations':len(events),
            'lines_before':len(lines),'lines_after':len(out),
            'events':events,'official_verified':False}
    (a.out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print('K200_CCX_FACTOR_SUMMARY',json.dumps({k:v for k,v in report.items() if k!='events'}))
    print('K200_CCX_FACTOR_REPORT',str(a.out/'report.json'))

if __name__=='__main__':main()
