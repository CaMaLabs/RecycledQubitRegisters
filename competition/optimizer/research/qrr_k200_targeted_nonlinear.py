"""Target eligible 5/6-wire CCX regions and run bounded exact resynthesis.

Unlike the previous 4-wire run, this first enumerates all qualifying windows,
deduplicates overlaps, then spends the synthesis budget only on eligible regions.
"""
import argparse
import json
import time
from pathlib import Path
from competition.optimizer.autonomous.core import cost, parse, prove, sha
from competition.optimizer.research.invsqrt_cumulative_campaign_k200 import regions
from competition.optimizer.research.qrr_k200_nonlinear_synthesis import synthesize

ALLOWED={'X','CX','CCX','SWAP'}

def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--source',type=Path,required=True)
 p.add_argument('--out',type=Path,required=True)
 p.add_argument('--span',type=int,default=48)
 p.add_argument('--stride',type=int,default=2)
 p.add_argument('--max-wires',type=int,default=6)
 p.add_argument('--max-windows',type=int,default=20000)
 p.add_argument('--max-regions',type=int,default=100)
 p.add_argument('--affine-depth',type=int,default=2)
 p.add_argument('--seconds-per-region',type=float,default=2.0)
 p.add_argument('--backend',choices=('cython','python'),default='cython')
 a=p.parse_args()
 if not 5<=a.max_wires<=6 or a.span<3 or a.stride<1 or a.max_windows<1 or a.max_regions<1 or a.seconds_per_region<=0 or not 0<=a.affine_depth<=3:
  p.error('invalid limits')
 raw=a.source.read_bytes()
 lines=raw.decode().splitlines(keepends=True)
 candidates=[]
 scanned=0
 for start,stop,gates in regions(lines,a.span,a.stride,a.max_wires):
  scanned+=1
  if scanned>a.max_windows:break
  if sum(g.op=='CCX' for g in gates)<2:continue
  if any(g.op not in ALLOWED for g in gates):continue
  wires=sorted({q for g in gates for q in g.q})
  if len(wires)>a.max_wires:continue
  candidates.append((start,stop,gates,wires))
 # Prefer the smallest wire footprint and most CCX gates per region.
 candidates.sort(key=lambda x:(len(x[3]),-sum(g.op=='CCX' for g in x[2]),x[0]))
 selected=[]
 occupied=[]
 for start,stop,gates,wires in candidates:
  if any(start<e and stop>s for s,e in occupied):continue
  selected.append((start,stop,gates,wires))
  occupied.append((start,stop))
  if len(selected)>=a.max_regions:break
 hits=[]
 proofs=0
 t0=time.monotonic()
 for index,(start,stop,gates,wires) in enumerate(selected,1):
  replacement,tested=synthesize(gates,wires,a.affine_depth,
    time.monotonic()+a.seconds_per_region,a.backend)
  proofs+=tested
  if replacement is None:continue
  if cost(replacement)>=cost(gates):continue
  # Explicit final proof, independent of the synthesis search.
  result=prove(gates,replacement,max_wires=a.max_wires,backend=a.backend)
  if result.get('status')!='EXACT':continue
  event={'start':start,'stop':stop,'wires':wires,
         'before_cost':cost(gates),'after_cost':cost(replacement),
         'replacement':[g.text().strip() for g in replacement]}
  hits.append((start,stop,replacement,event))
  print('K200_TARGETED_NONLINEAR_HIT',json.dumps(event),flush=True)
 output=list(lines)
 for start,stop,replacement,_ in sorted(hits,key=lambda x:x[0],reverse=True):
  original=''.join(lines[start:stop])
  ending='\r\n' if '\r\n' in original else '\n'
  output[start:stop]=[g.text().rstrip('\r\n')+ending for g in replacement]
 result_bytes=''.join(output).encode()
 a.out.mkdir(parents=True,exist_ok=True)
 (a.out/'candidate.kmx').write_bytes(result_bytes)
 report={'source_sha256':sha(raw),'candidate_sha256':sha(result_bytes),
         'windows_scanned':min(scanned,a.max_windows),
         'eligible_windows':len(candidates),'nonoverlapping_regions':len(selected),
         'candidates_proved':proofs,'exact_rewrites':len(hits),
         'ccx_removed':sum(sum(g.op=='CCX' for g in
             next(x[2] for x in selected if x[0]==s and x[1]==e))-
             sum(g.op=='CCX' for g in replacement)
             for s,e,replacement,_ in hits),
         'elapsed_seconds':round(time.monotonic()-t0,3),
         'events':[event for _,_,_,event in hits],
         'official_verified':False}
 (a.out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
 print('K200_TARGETED_NONLINEAR_SUMMARY',json.dumps({k:v for k,v in report.items() if k!='events'}),flush=True)

if __name__=='__main__':main()
