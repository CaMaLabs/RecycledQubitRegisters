"""Search exact CCX factoring across interleaved, independent instructions.

This is a conservative first dependency-aware algebraic pass, not arbitrary
nonlinear synthesis. No rewrites occur without full local proof.
"""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from competition.optimizer.autonomous.core import Gate, parse, prove

SAFE={"X","CX","CCX","SWAP"}
def wires(g): return set(g.q)
def canonical(g):
    return (g.op, tuple(sorted(g.q[:2]))+(g.q[2],)) if g.op=="CCX" else (g.op,tuple(g.q))
def scan(path, out, max_span, max_wires, max_proofs, backend, apply):
    raw=path.read_bytes()
    lines=raw.decode("utf-8").splitlines(keepends=True)
    gates=[]
    for line in lines:
        try: gates.append(parse(line))
        except Exception: gates.append(None)
    counts=Counter()
    hits=[]
    reserved=set()
    proofs=0
    for i,g in enumerate(gates):
        if g is None or g.op!="CCX" or i in reserved:continue
        a,b,t=g.q
        for j in range(i+1,min(len(gates),i+max_span+1)):
            h=gates[j]
            if h is None or h.op not in SAFE:
                counts["barriers"]+=1
                break
            if h.op!="CCX" or j in reserved:continue
            if h.q[2]!=t:continue
            shared=set(g.q[:2]) & set(h.q[:2])
            if len(shared)!=1:continue
            common=next(iter(shared))
            first_other=next(x for x in g.q[:2] if x!=common)
            second_other=next(x for x in h.q[:2] if x!=common)
            if len({common,first_other,second_other,t})!=4:continue
            middle=gates[i+1:j]
            # Both original CCX operations must commute across middle gates.
            # Disjointness is deliberately conservative; no phase crossing.
            if any(wires(m)&{common,first_other,second_other,t} for m in middle):
                counts["dependency_blocked"]+=1
                continue
            touched=set().union(*(wires(x) for x in gates[i:j+1]))
            if len(touched)>max_wires:
                counts["width_blocked"]+=1
                continue
            counts["factoring_candidates"]+=1
            if proofs>=max_proofs:break
            # CCX(a,b,t) CCX(a,c,t) == CX(b,c) CCX(a,c,t) CX(b,c)
            cx=Gate("CX",(first_other,second_other))
            merged=Gate("CCX",tuple(sorted((common,second_other)))+(t,))
            before=gates[i:j+1]
            after=[cx,merged,cx]+middle
            proofs+=1
            try:
                result=prove(before,after,max_wires=max_wires,backend=backend)
            except Exception as exc:
                counts["proof_errors"]+=1
                if counts["proof_errors"]<=3:
                    print("PROOF_ERROR",repr(exc),flush=True)
                continue
            if result.get("status")!="EXACT":
                counts["proof_rejected"]+=1
                continue
            hits.append((i,j,after,{"start_line":i+1,"end_line":j+1,
                 "wires":sorted(touched),"ccx_before":2,"ccx_after":1,
                 "cx_added":2,"proof":"EXACT"}))
            reserved.update(range(i,j+1))
            counts["exact_rewrites"]+=1
            break
        if proofs>=max_proofs:break
    output=list(lines)
    if apply:
        for i,j,replacement,_ in sorted(hits,reverse=True,key=lambda x:x[0]):
            ending="\r\n" if "\r\n" in "".join(lines[i:j+1]) else "\n"
            output[i:j+1]=[x.text().rstrip("\r\n")+ending for x in replacement]
    candidate="".join(output).encode("utf-8")
    out.mkdir(parents=True,exist_ok=True)
    report={"source":str(path),
      "source_sha256":hashlib.sha256(raw).hexdigest(),
      "candidate_sha256":hashlib.sha256(candidate).hexdigest(),
      "proofs_attempted":proofs,"counts":dict(counts),
      "ccx_removed":len(hits) if apply else 0,
      "verified_opportunities":len(hits),
      "applied":apply,"events":[x[3] for x in hits],
      "official_verified":False,
      "caveat":"Only disjoint-middle CCX pair factoring; exact local proofs, not official circuit verification."}
    (out/"report.json").write_text(json.dumps(report,indent=2)+"\n")
    if apply:(out/"candidate.kmx").write_bytes(candidate)
    print("FACTORED_CONE_SUMMARY",json.dumps({k:v for k,v in report.items() if k!="events"}),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--max-span",type=int,default=512)
    p.add_argument("--max-wires",type=int,default=8)
    p.add_argument("--max-proofs",type=int,default=1000)
    p.add_argument("--backend",choices=("python","cython"),default="cython")
    p.add_argument("--apply",action="store_true")
    a=p.parse_args()
    if not 4<=a.max_wires<=10 or a.max_span<2 or a.max_proofs<1:
        p.error("invalid limits")
    scan(a.source,a.out,a.max_span,a.max_wires,a.max_proofs,a.backend,a.apply)
if __name__=="__main__":main()
