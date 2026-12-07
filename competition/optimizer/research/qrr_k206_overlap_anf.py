"""K206: ANF-guided overlapping-dependency CCX factoring.

Enumerates bounded reversible windows containing CCX pairs, including windows
with control/target interference. Generates factoring variants, compares exact
GF(2) algebraic normal forms for every output and dirty input, and independently
proves any symbolic match. Phase/nonclassical gates are hard barriers.
No official verification is implied.
"""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from competition.optimizer.autonomous.core import cost, parse, prove
from competition.optimizer.research.qrr_k200_anf_factor import (
    ALLOWED, anf, factor_candidates,
)

def run(source, out, span, stride, max_wires, max_windows, max_proofs, backend, apply):
    raw=source.read_bytes()
    lines=raw.decode("utf-8").splitlines(keepends=True)
    gates=[]
    for line in lines:
        try:gates.append(parse(line))
        except (ValueError,TypeError):gates.append(None)
    stats=Counter()
    hits=[]
    occupied=set()
    proofs=0
    for start in range(0,len(gates),stride):
        if stats["windows_scanned"]>=max_windows:break
        stats["windows_scanned"]+=1
        if any(k in occupied for k in range(start,min(len(gates),start+span))):
            stats["overlap_skipped"]+=1
            continue
        window=[]
        support=set()
        for k in range(start,min(len(gates),start+span)):
            g=gates[k]
            if g is None or g.op not in ALLOWED:
                stats["barrier_windows"]+=1
                break
            support.update(g.q)
            if len(support)>max_wires:
                stats["width_windows"]+=1
                break
            window.append(g)
        if len(window)<2:continue
        if sum(g.op=="CCX" for g in window)<2:continue
        stats["eligible_windows"]+=1
        # Compute exact symbolic behavior; unlike structural dependency
        # matching, this permits overlapping intervening gates.
        wires=sorted(support)
        try:signature=anf(window,wires)
        except (ValueError,KeyError):
            stats["anf_errors"]+=1
            continue
        for replacement,detail in factor_candidates(window):
            stats["factor_variants"]+=1
            if sum(g.op=="CCX" for g in replacement)>=sum(g.op=="CCX" for g in window):
                continue
            if cost(replacement)>=cost(window):
                stats["cost_rejected"]+=1
                continue
            try:equivalent=(anf(replacement,wires)==signature)
            except (ValueError,KeyError):
                stats["anf_errors"]+=1
                continue
            if not equivalent:
                stats["anf_rejected"]+=1
                continue
            stats["anf_matches"]+=1
            if proofs>=max_proofs:
                stats["proof_limit"]+=1
                break
            proofs+=1
            try:proof=prove(window,replacement,max_wires=max_wires,backend=backend)
            except Exception as exc:
                stats["proof_errors"]+=1
                if stats["proof_errors"]<=3:print("K206_PROOF_ERROR",repr(exc),flush=True)
                continue
            if proof.get("status")!="EXACT":
                stats["proof_rejected"]+=1
                continue
            end=start+len(window)
            hits.append((start,end,replacement,{
                "start_line":start+1,"end_line":end,"wires":wires,
                "before_ccx":sum(g.op=="CCX" for g in window),
                "after_ccx":sum(g.op=="CCX" for g in replacement),
                "before_cost":cost(window),"after_cost":cost(replacement),
                "factor":detail,"proof_status":"EXACT"}))
            occupied.update(range(start,end))
            stats["exact_rewrites"]+=1
            print("K206_HIT",json.dumps(hits[-1][3]),flush=True)
            break
        if proofs>=max_proofs:break
    output=list(lines)
    if apply:
        for start,end,replacement,_ in sorted(hits,key=lambda x:x[0],reverse=True):
            newline="\r\n" if "\r\n" in "".join(lines[start:end]) else "\n"
            output[start:end]=[g.text().rstrip("\r\n")+newline for g in replacement]
    candidate="".join(output).encode("utf-8")
    out.mkdir(parents=True,exist_ok=True)
    report={
        "source":str(source),
        "source_sha256":hashlib.sha256(raw).hexdigest(),
        "candidate_sha256":hashlib.sha256(candidate).hexdigest(),
        "parameters":{"span":span,"stride":stride,"max_wires":max_wires,
                      "max_windows":max_windows,"max_proofs":max_proofs},
        "counts":dict(stats),"proofs_attempted":proofs,
        "verified_opportunities":len(hits),
        "ccx_removed":sum(x[3]["before_ccx"]-x[3]["after_ccx"] for x in hits) if apply else 0,
        "applied":apply,"events":[x[3] for x in hits],
        "official_verified":False,
        "limitations":"Contiguous bounded X/CX/CCX/SWAP regions only; exact ANF plus independent local proof. Not general noncontiguous extraction."
    }
    (out/"report.json").write_text(json.dumps(report,indent=2)+"\n")
    if apply:(out/"candidate.kmx").write_bytes(candidate)
    print("K206_SUMMARY",json.dumps({k:v for k,v in report.items() if k!="events"}),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--span",type=int,default=32)
    p.add_argument("--stride",type=int,default=2)
    p.add_argument("--max-wires",type=int,default=8)
    p.add_argument("--max-windows",type=int,default=20000)
    p.add_argument("--max-proofs",type=int,default=1000)
    p.add_argument("--backend",choices=("python","cython"),default="cython")
    p.add_argument("--apply",action="store_true")
    a=p.parse_args()
    if not 4<=a.max_wires<=10 or a.span<2 or a.stride<1 or a.max_windows<1 or a.max_proofs<1:
        p.error("invalid limits")
    run(a.source,a.out,a.span,a.stride,a.max_wires,a.max_windows,a.max_proofs,a.backend,a.apply)
if __name__=="__main__":main()
