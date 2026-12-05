"""Search noncontiguous CX/CCX conjugation identities in bounded KMX windows.

Every candidate is checked against the entire original window, including
intervening gates and dirty ancilla states. No assumption that intervening
operations commute is made: the exact prover decides.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from competition.optimizer.autonomous.core import Gate, parse, prove, sha, cost

def candidate(gates, ix):
    x,y,z,w=(gates[i] for i in ix)
    if x.op!='CX' or z!=x or y.op!='CCX' or w.op!='CCX':
        return None
    b,c=x.q
    if len({b,c,*y.q,*w.q})!=4 or y.q[2]!=w.q[2]:
        return None
    shared=set(y.q[:2])&set(w.q[:2])
    if len(shared)!=1:return None
    a=next(iter(shared))
    if set(y.q[:2])!={a,c} or set(w.q[:2])!={a,b}:return None
    replacement=Gate('CCX',tuple(sorted((a,c)))+(y.q[2],))
    # Delete all four, insert replacement at the first position. Prover
    # checks any intervening operations, so unsafe reorderings are rejected.
    out=[]
    drop=set(ix)
    for i,g in enumerate(gates):
        if i==ix[0]:out.append(replacement)
        if i not in drop:out.append(g)
    return out

def scan(gates,max_gap):
    n=len(gates)
    for i,x in enumerate(gates):
        if x.op!='CX':continue
        stop=min(n,i+max_gap+4)
        for j in range(i+1,stop):
            if gates[j].op!='CCX':continue
            for k in range(j+1,stop):
                if gates[k]!=x:continue
                for l in range(k+1,stop):
                    if gates[l].op!='CCX':continue
                    ix=(i,j,k,l)
                    proposal=candidate(gates,ix)
                    if proposal is not None:yield ix,proposal

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--out',type=Path,default=Path('/tmp/qrr-k200-commuting-ccx'))
    p.add_argument('--span',type=int,default=48)
    p.add_argument('--stride',type=int,default=4)
    p.add_argument('--max-gap',type=int,default=12)
    p.add_argument('--max-wires',type=int,default=8)
    p.add_argument('--max-windows',type=int,default=12000)
    p.add_argument('--backend',choices=('cython','python'),default='cython')
    a=p.parse_args()
    if not a.source.is_file():p.error('source is not a file')
    if a.span<4 or a.stride<1 or a.max_gap<0 or not 2<=a.max_wires<=10:p.error('invalid limits')
    raw=a.source.read_bytes()
    lines=raw.decode().splitlines(keepends=True)
    # Do not require K200 PIN; supports K204 checkpoint with explicit source.
    from competition.optimizer.research.invsqrt_cumulative_campaign_k200 import regions
    stats=Counter();hits=[];selected=[];end_selected=-1
    for start,stop,gates in regions(lines,a.span,a.stride,a.max_wires):
        if stats['windows']>=a.max_windows:break
        stats['windows']+=1
        if start<end_selected:continue
        if sum(g.op=='CCX' for g in gates)<2:continue
        stats['eligible_windows']+=1
        best=None
        for indices,after in scan(gates,a.max_gap):
            stats['patterns']+=1
            if cost(after)>=cost(gates):continue
            stats['cost_improving']+=1
            proof=prove(gates,after,a.max_wires,backend=a.backend)
            stats['proofs']+=1
            if proof['status']!='EXACT':continue
            stats['exact']+=1
            if best is None or cost(after)<cost(best[0]):
                best=(after,indices)
        if best is None:continue
        after,indices=best
        event={'start':start,'stop':stop,'indices':indices,
               'ccx_before':sum(g.op=='CCX' for g in gates),
               'ccx_after':sum(g.op=='CCX' for g in after)}
        hits.append(event)
        selected.append((start,stop,[g.text() for g in after]))
        end_selected=stop
        print('K200_COMMUTING_CCX_HIT',json.dumps(event),flush=True)
    updated=list(lines)
    for start,stop,replacement in reversed(selected):
        updated[start:stop]=replacement
    child=''.join(updated).encode()
    a.out.mkdir(parents=True,exist_ok=True)
    (a.out/'candidate.kmx').write_bytes(child)
    report={'source_sha256':sha(raw),'candidate_sha256':sha(child),
            'source_lines':len(lines),'candidate_lines':len(updated),
            'selected_ccx_eliminations':len(selected),
            'stats':dict(stats),'events':hits,
            'official_verified':False}
    (a.out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print('K200_COMMUTING_CCX_SUMMARY',json.dumps({k:v for k,v in report.items() if k!='events'}),flush=True)

if __name__=='__main__':main()
