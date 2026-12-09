"""K208: dependency-closed noncontiguous reversible synthesis.

For each CCX anchor, choose up to four wires from nearby nonlinear gates.
Extract only gates wholly supported on those wires. Any gate that crosses
the chosen-wire boundary, including phase/unknown operations, terminates
the slice. Skipped gates are strictly disjoint and therefore commute with
the slice. Replace the selected gates at the first selected instruction
only after exact full-basis permutation comparison AND independent proof.

Conservative, fail-closed: this is a commuting dependency slice, not an
arbitrary causal-cone optimizer. Original KMX is never overwritten.
"""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from competition.optimizer.autonomous.core import Gate, parse, prove
from competition.optimizer.research.qrr_k207_permutation_mitm import (
    dictionary, apply_perm, find_replacement,
)

ALLOWED={"X","CX","CCX","SWAP"}

def extract(gates,start,chosen,max_span,max_selected):
    selected=[]
    skipped=0
    stop=min(len(gates),start+max_span)
    for k in range(start,stop):
        g=gates[k]
        if g is None:
            return selected,skipped,"unparsed"
        touching=set(g.q)&chosen
        if not touching:
            skipped+=1
            continue
        if g.op not in ALLOWED:
            return selected,skipped,"phase_or_unknown"
        if not set(g.q)<=chosen:
            return selected,skipped,"cross_boundary"
        selected.append(k)
        if len(selected)>=max_selected:
            return selected,skipped,"selected_limit"
    return selected,skipped,"span_limit"

def run(source,out,max_wires,max_span,max_selected,max_anchors,max_proofs,backend,apply):
    raw=source.read_bytes()
    lines=raw.decode("utf-8").splitlines(keepends=True)
    gates=[]
    parse_fail=0
    for line in lines:
        try:g=parse(line)
        except Exception:g=None
        if g is None:parse_fail+=1
        gates.append(g)
    stats=Counter()
    tables={n:dictionary(n) for n in range(3,max_wires+1)}
    hits=[]
    reserved=set()
    proofs=0
    anchors=[i for i,g in enumerate(gates) if g is not None and g.op=="CCX"]
    for start in anchors[:max_anchors]:
        if start in reserved:continue
        first=gates[start]
        candidate_sets=set()
        base=frozenset(first.q)
        if len(base)<=max_wires:candidate_sets.add(base)
        # Augment anchor wires with nearby CCX wires, including shared
        # target/control cases. Do not assume nearby gates commute.
        for k in range(start+1,min(len(gates),start+max_span)):
            g=gates[k]
            if g is None or g.op!="CCX":continue
            union=frozenset(set(first.q)|set(g.q))
            if len(union)<=max_wires:candidate_sets.add(union)
        for chosen_tuple in sorted(candidate_sets,key=lambda x:(len(x),tuple(sorted(x)))):
            chosen=set(chosen_tuple)
            positions,skipped,reason=extract(gates,start,chosen,max_span,max_selected)
            stats["slices_examined"]+=1
            stats["stop_"+reason]+=1
            if not positions or positions[0]!=start:continue
            if len(positions)<2 or sum(gates[k].op=="CCX" for k in positions)<2:continue
            if any(k in reserved for k in positions):continue
            stats["eligible_slices"]+=1
            stats["disjoint_gates_skipped"]+=skipped
            wires=sorted(set().union(*(set(gates[k].q) for k in positions)))
            if len(wires)<3 or len(wires)>max_wires:continue
            ix={w:i for i,w in enumerate(wires)}
            original=[gates[k] for k in positions]
            local=[Gate(g.op,tuple(ix[q] for q in g.q)) for g in original]
            permutation=tuple(range(1<<len(wires)))
            for g in local:permutation=apply_perm(permutation,g)
            candidate=find_replacement(
                permutation,tables[len(wires)],
                sum(g.op=="CCX" for g in original))
            if candidate is None:continue
            stats["synthesis_hits"]+=1
            replacement=[Gate(g.op,tuple(wires[q] for q in g.q)) for g in candidate]
            if proofs>=max_proofs:break
            proofs+=1
            try:proof=prove(original,replacement,max_wires=max_wires,backend=backend)
            except Exception as exc:
                stats["proof_errors"]+=1
                if stats["proof_errors"]<=3:print("K208_PROOF_ERROR",repr(exc),flush=True)
                continue
            if proof.get("status")!="EXACT":
                stats["proof_rejected"]+=1
                continue
            event={"start_line":positions[0]+1,"end_line":positions[-1]+1,
                   "selected_lines":[k+1 for k in positions],
                   "wires":wires,"disjoint_skipped":skipped,
                   "ccx_before":sum(g.op=="CCX" for g in original),
                   "ccx_after":sum(g.op=="CCX" for g in replacement),
                   "replacement":[g.text().strip() for g in replacement],
                   "proof_status":"EXACT"}
            hits.append((positions,replacement,event))
            reserved.update(positions)
            stats["exact_rewrites"]+=1
            print("K208_HIT",json.dumps(event),flush=True)
            break
        if proofs>=max_proofs:break
    output=list(lines)
    if apply:
        # Replacements are inserted at the first selected gate; intervening
        # skipped gates are disjoint from the slice and therefore commute.
        # No gate outside selected positions is changed.
        for positions,replacement,_ in hits:
            first=positions[0]
            newline="\r\n" if "\r\n" in lines[first] else "\n"
            output[first]="".join(g.text().rstrip("\r\n")+newline for g in replacement)
            for k in positions[1:]:output[k]=""
    result="".join(output).encode("utf-8")
    out.mkdir(parents=True,exist_ok=True)
    report={
        "source":str(source),
        "source_sha256":hashlib.sha256(raw).hexdigest(),
        "candidate_sha256":hashlib.sha256(result).hexdigest(),
        "parse_none_lines":parse_fail,
        "parameters":{"max_wires":max_wires,"max_span":max_span,
                      "max_selected":max_selected,"max_anchors":max_anchors,
                      "max_proofs":max_proofs},
        "dictionary_sizes":{str(k):len(v) for k,v in tables.items()},
        "counts":dict(stats),"proofs_attempted":proofs,
        "verified_opportunities":len(hits),
        "ccx_removed":sum(h[2]["ccx_before"]-h[2]["ccx_after"] for h in hits) if apply else 0,
        "applied":apply,"events":[h[2] for h in hits],
        "official_verified":False,
        "caveat":"Only isolated commuting slices; exact local proofs; official full-circuit verification still required."
    }
    (out/"report.json").write_text(json.dumps(report,indent=2)+"\n")
    if apply:(out/"candidate.kmx").write_bytes(result)
    print("K208_SUMMARY",json.dumps({k:v for k,v in report.items() if k!="events"}),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--max-wires",type=int,choices=(3,4),default=4)
    p.add_argument("--max-span",type=int,default=256)
    p.add_argument("--max-selected",type=int,default=32)
    p.add_argument("--max-anchors",type=int,default=1090)
    p.add_argument("--max-proofs",type=int,default=100)
    p.add_argument("--backend",choices=("python","cython"),default="cython")
    p.add_argument("--apply",action="store_true")
    a=p.parse_args()
    if min(a.max_span,a.max_selected,a.max_anchors,a.max_proofs)<1:p.error("invalid limits")
    run(a.source,a.out,a.max_wires,a.max_span,a.max_selected,
        a.max_anchors,a.max_proofs,a.backend,a.apply)
if __name__=="__main__":main()
