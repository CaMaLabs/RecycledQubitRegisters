"""Diagnose CCX spacing, wire footprints and nonlinear window eligibility.

Read-only analysis of KMX; preserves unsupported instructions as barriers.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from competition.optimizer.autonomous.core import parse,sha
from competition.optimizer.research.invsqrt_cumulative_campaign_k200 import regions

def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--source',type=Path,required=True)
 p.add_argument('--out',type=Path,default=Path('/tmp/qrr-ccx-geometry'))
 p.add_argument('--span',type=int,default=48)
 p.add_argument('--stride',type=int,default=2)
 p.add_argument('--windows',type=int,default=20000)
 a=p.parse_args()
 if not a.source.is_file():p.error('source must be a file')
 lines=a.source.read_text().splitlines(keepends=True)
 parsed=[parse(line) for line in lines]
 ccx=[i for i,g in enumerate(parsed) if g is not None and g.op=='CCX']
 distances=Counter()
 pairs=[]
 for i,j in zip(ccx,ccx[1:]):
  between=parsed[i:j+1]
  footprint=len({q for g in between if g is not None for q in g.q})
  barriers=sum(g is None for g in between)
  phase=sum(g is not None and g.op not in ('X','CX','CCX','SWAP') for g in between)
  d=j-i
  distances[str(min(d//8*8,256))]+=1
  pairs.append({'start':i,'end':j,'distance':d,'wires':footprint,
                'barriers':barriers,'phase_gates':phase,
                'shared_controls':len(set(parsed[i].q[:2])&set(parsed[j].q[:2])),
                'same_target':parsed[i].q[2]==parsed[j].q[2]})
 counters=Counter()
 by_width={str(n):Counter() for n in (4,5,6,8,10)}
 for start,stop,gates in regions(lines,a.span,a.stride,10):
  if counters['scanned']>=a.windows:break
  counters['scanned']+=1
  nccx=sum(g.op=='CCX' for g in gates)
  if nccx<2:
   counters['less_than_two_ccx']+=1
   continue
  counters['two_or_more_ccx']+=1
  wires=len({q for g in gates for q in g.q})
  phase=any(g.op not in ('X','CX','CCX','SWAP') for g in gates)
  for width in (4,5,6,8,10):
   if wires<=width:
    by_width[str(width)]['fits']+=1
    if phase:by_width[str(width)]['phase_barrier']+=1
    else:by_width[str(width)]['eligible']+=1
  if phase:counters['phase_barrier']+=1
  if wires>4:counters['over_four_wires']+=1
 pairs.sort(key=lambda x:(x['barriers']>0,x['phase_gates']>0,x['wires'],x['distance']))
 report={'source_sha256':sha(''.join(lines)),'line_count':len(lines),
         'ccx_count':len(ccx),'consecutive_ccx_distances_bucket8':dict(distances),
         'window_counts':dict(counters),
         'eligibility_by_max_wires':{k:dict(v) for k,v in by_width.items()},
         'closest_pairs':pairs[:100]}
 a.out.mkdir(parents=True,exist_ok=True)
 (a.out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
 print('K200_CCX_GEOMETRY',json.dumps({k:v for k,v in report.items() if k!='closest_pairs'}),flush=True)
 print('K200_CCX_GEOMETRY_REPORT',str(a.out/'report.json'),flush=True)

if __name__=='__main__':main()
