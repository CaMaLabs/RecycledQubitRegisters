"""Bounded nonlinear resynthesis: one CCX with affine conjugation.

Search CCX-containing windows for an equivalent circuit with exactly one
CCX and a bounded number of X/CX gates. Full-basis exact proof guards every
accepted rewrite, including dirty ancillas and phase behavior. This is a
deliberately bounded synthesis experiment, not an optimality claim.
"""
import argparse
import itertools
import json
from pathlib import Path
import time
from competition.optimizer.autonomous.core import Gate, parse, prove, cost, sha
from competition.optimizer.research.invsqrt_cumulative_campaign_k200 import regions

def affine_alphabet(wires):
    return ([Gate('X',(q,)) for q in wires]+
            [Gate('CX',(a,b)) for a in wires for b in wires if a!=b])

def synthesize(gates,wires,depth,deadline,backend):
    # Build short affine wrappers, then place a CCX at any point in each.
    # Enumerate total affine length <= depth, not depth on each side.
    alphabet=affine_alphabet(wires)
    ccxs=[Gate('CCX',tuple(sorted((a,b)))+(t,))
          for t in wires for a,b in itertools.combinations((x for x in wires if x!=t),2)]
    before=cost(gates)
    if before[0]<2:return None,0
    tested=0
    for n in range(depth+1):
        for seq in itertools.product(alphabet,repeat=n):
            if time.monotonic()>=deadline:return None,tested
            # Cheap involution pruning.
            if any(seq[i]==seq[i+1] for i in range(n-1)):continue
            for cut in range(n+1):
                for ccx in ccxs:
                    cand=list(seq[:cut])+[ccx]+list(seq[cut:])
                    if cost(cand)>=before:continue
                    tested+=1
                    if prove(gates,cand,len(wires),backend=backend)['status']=='EXACT':
                        return cand,tested
    return None,tested

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--out',type=Path,default=Path('/tmp/qrr-k200-nonlinear'))
    p.add_argument('--max-wires',type=int,default=4)
    p.add_argument('--span',type=int,default=20)
    p.add_argument('--stride',type=int,default=2)
    p.add_argument('--windows',type=int,default=1500)
    p.add_argument('--affine-depth',type=int,default=2)
    p.add_argument('--seconds-per-window',type=float,default=0.5)
    p.add_argument('--backend',choices=('cython','python'),default='cython')
    a=p.parse_args()
    if not a.source.is_file():p.error('source is not a file')
    if not 3<=a.max_wires<=6 or not 0<=a.affine_depth<=4 or a.span<3 or a.stride<1 or a.windows<1 or a.seconds_per_window<=0:p.error('invalid limits')
    raw=a.source.read_bytes()
    lines=raw.decode().splitlines(keepends=True)
    scanned=eligible=tested=0
    accepted=[]
    last_end=-1
    t0=time.monotonic()
    for start,stop,gates in regions(lines,a.span,a.stride,a.max_wires):
        if scanned>=a.windows:break
        scanned+=1
        if start<last_end:continue
        if sum(g.op=='CCX' for g in gates)<2:continue
        if any(g.op not in ('X','CX','CCX','SWAP') for g in gates):continue
        wires=sorted({q for g in gates for q in g.q})
        if len(wires)>a.max_wires:continue
        eligible+=1
        candidate,n=synthesize(gates,wires,a.affine_depth,time.monotonic()+a.seconds_per_window,a.backend)
        tested+=n
        if candidate is None:continue
        event={'start':start,'stop':stop,'wires':wires,
               'before_cost':cost(gates),'after_cost':cost(candidate),
               'replacement':[g.text().strip() for g in candidate]}
        accepted.append((start,stop,candidate,event))
        last_end=stop
        print('K200_NONLINEAR_HIT',json.dumps(event),flush=True)
    out=list(lines)
    for start,stop,candidate,_ in reversed(accepted):
        out[start:stop]=[g.text() for g in candidate]
    child=''.join(out).encode()
    a.out.mkdir(parents=True,exist_ok=True)
    (a.out/'candidate.kmx').write_bytes(child)
    report={'source_sha256':sha(raw),'candidate_sha256':sha(child),
            'windows_scanned':scanned,'eligible_nonlinear_windows':eligible,
            'candidates_proved':tested,'exact_rewrites':len(accepted),
            'ccx_removed':sum(sum(parse(x).op=='CCX' for x in lines[s:e])-
                              sum(g.op=='CCX' for g in cand) for s,e,cand,_ in accepted),
            'elapsed_seconds':round(time.monotonic()-t0,3),
            'events':[event for *_,event in accepted],
            'official_verified':False}
    (a.out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print('K200_NONLINEAR_SUMMARY',json.dumps({k:v for k,v in report.items() if k!='events'}),flush=True)

if __name__=='__main__':main()
