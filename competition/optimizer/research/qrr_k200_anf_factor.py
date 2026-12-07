"""ANF-guided CCX pair factoring with exact full-basis verification.

For each reversible region, propagate algebraic normal forms (ANFs) over GF(2).
Search CCX pairs sharing a target and one control. Their quadratic terms
a*b XOR a*c = a*(b XOR c) suggest replacing two CCX with one CCX
conjugated by CX. Unlike a contiguous matcher, test placements on both
sides of intervening gates and accept only a full exact local proof.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from competition.optimizer.autonomous.core import Gate,cost,parse,prove,sha
from competition.optimizer.research.invsqrt_cumulative_campaign_k200 import regions

ALLOWED={'X','CX','CCX','SWAP'}
def xor(a,b):return a^b
def mul(a,b):
 r=set()
 for x in a:
  for y in b:
   z=x|y
   if z in r:r.remove(z)
   else:r.add(z)
 return r

def anf(gates,wires):
 ix={w:i for i,w in enumerate(wires)}
 p={w:{1<<ix[w]} for w in wires}
 for g in gates:
  if g.op=='X':p[g.q[0]]=xor(p[g.q[0]],{0})
  elif g.op=='CX':p[g.q[1]]=xor(p[g.q[1]],p[g.q[0]])
  elif g.op=='CCX':p[g.q[2]]=xor(p[g.q[2]],mul(p[g.q[0]],p[g.q[1]]))
  elif g.op=='SWAP':p[g.q[0]],p[g.q[1]]=p[g.q[1]],p[g.q[0]]
  else:raise ValueError(g.op)
 return p

def factor_candidates(gates):
 positions=[i for i,g in enumerate(gates) if g.op=='CCX']
 for ii,i in enumerate(positions):
  first=gates[i]
  for j in positions[ii+1:]:
   second=gates[j]
   if first.q[2]!=second.q[2]:continue
   common=set(first.q[:2])&set(second.q[:2])
   if len(common)!=1:continue
   a=next(iter(common))
   b=next(q for q in first.q[:2] if q!=a)
   c=next(q for q in second.q[:2] if q!=a)
   t=first.q[2]
   if len({a,b,c,t})!=4:continue
   # Replace CCX(a,b,t) and CCX(a,c,t) by one CCX and
   # two CX gates. Several placement variants are tested because
   # intermediate affine gates can change where conjugation is legal.
   for source,other in ((b,c),(c,b)):
    cx=Gate('CX',(source,other))
    ccx=Gate('CCX',tuple(sorted((a,other)))+(t,))
    for anchor in (i,j):
     for left in (i,j):
      for right in (i,j+1):
       if right<left:continue
       new=[]
       for k,g in enumerate(gates):
        if k==left:new.append(cx)
        if k==anchor:new.append(ccx)
        if k==right:new.append(cx)
        if k not in (i,j):new.append(g)
       if left==len(gates):new.append(cx)
       if right==len(gates):new.append(cx)
       yield new,(i,j,a,b,c,t,source,other,anchor,left,right)

def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--source',type=Path,required=True)
 p.add_argument('--out',type=Path,required=True)
 p.add_argument('--span',type=int,default=48)
 p.add_argument('--stride',type=int,default=2)
 p.add_argument('--max-wires',type=int,default=6)
 p.add_argument('--max-windows',type=int,default=20000)
 p.add_argument('--max-regions',type=int,default=100)
 p.add_argument('--max-proofs',type=int,default=30000)
 p.add_argument('--backend',choices=('cython','python'),default='cython')
 a=p.parse_args()
 if not 4<=a.max_wires<=10 or a.span<4 or a.stride<1 or min(a.max_windows,a.max_regions,a.max_proofs)<1:p.error('invalid limits')
 raw=a.source.read_bytes()
 lines=raw.decode().splitlines(keepends=True)
 scanned=0; eligible=[]
 for s,e,g in regions(lines,a.span,a.stride,a.max_wires):
  scanned+=1
  if scanned>a.max_windows:break
  if sum(x.op=='CCX' for x in g)<2 or any(x.op not in ALLOWED for x in g):continue
  wires=sorted({q for x in g for q in x.q})
  eligible.append((s,e,g,wires))
 eligible.sort(key=lambda x:(len(x[3]),-sum(z.op=='CCX' for z in x[2]),x[0]))
 selected=[]; intervals=[]
 for entry in eligible:
  s,e=entry[:2]
  if any(s<hi and e>lo for lo,hi in intervals):continue
  selected.append(entry);intervals.append((s,e))
  if len(selected)>=a.max_regions:break
 proofs=0; anf_regions=0; hits=[]
 for s,e,g,wires in selected:
  # Exact symbolic representation of the complete region; no assumption
  # that ancillary wires begin in zero.
  signature_before=anf(g,wires)
  anf_regions+=1
  for replacement,detail in factor_candidates(g):
   if proofs>=a.max_proofs:break
   if cost(replacement)>=cost(g):continue
   # Fast exact symbolic filter before the slower independent verifier.
   if anf(replacement,wires)!=signature_before:continue
   proofs+=1
   if prove(g,replacement,max_wires=a.max_wires,backend=a.backend).get('status')!='EXACT':continue
   event={'start':s,'stop':e,'wires':wires,'before_cost':cost(g),
          'after_cost':cost(replacement),'factor':detail,
          'replacement':[x.text().strip() for x in replacement]}
   hits.append((s,e,replacement,event))
   print('K200_ANF_HIT',json.dumps(event),flush=True)
   break
  if proofs>=a.max_proofs:break
 output=list(lines)
 for s,e,replacement,_ in sorted(hits,key=lambda x:x[0],reverse=True):
  ending='\r\n' if '\r\n' in ''.join(lines[s:e]) else '\n'
  output[s:e]=[x.text().rstrip('\r\n')+ending for x in replacement]
 result=''.join(output).encode()
 a.out.mkdir(parents=True,exist_ok=True)
 (a.out/'candidate.kmx').write_bytes(result)
 report={'source_sha256':sha(raw),'candidate_sha256':sha(result),
         'windows_scanned':min(scanned,a.max_windows),
         'eligible_windows':len(eligible),'regions_analyzed':anf_regions,
         'exact_proofs':proofs,'exact_rewrites':len(hits),
         'ccx_removed':sum(sum(x.op=='CCX' for x in next(g for s2,e2,g,_ in selected if s2==s and e2==e))-sum(x.op=='CCX' for x in replacement) for s,e,replacement,_ in hits),
         'events':[x[3] for x in hits],'official_verified':False}
 (a.out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
 print('K200_ANF_SUMMARY',json.dumps({k:v for k,v in report.items() if k!='events'}),flush=True)

if __name__=='__main__':main()
