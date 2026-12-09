"""K208 dependency-sliced exact reversible resynthesis (diagnostic by default).

Starting at each CCX, grow a causal slice through operations touching its
active wires. Unrelated gates are skipped, but a candidate is accepted only
if EVERY skipped instruction is disjoint from the final slice support.
That strong condition permits moving all slice gates together without
changing the full circuit, including phase gates on unrelated wires.

Exact local permutation synthesis via K207 MITM, followed by independent
full-basis proof. Dirty ancillas are arbitrary basis inputs. No official
verification claim. This is a conservative commutation-closed slice, not a
general DAG-cut optimizer.
"""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from competition.optimizer.autonomous.core import Gate, parse, prove
from competition.optimizer.research.qrr_k207_permutation_mitm import (
    OPS, apply_perm, dictionary, find_replacement,
)

def parse_lines(lines):
    result=[]
    for line in lines:
        try: result.append(parse(line))
        except (ValueError,TypeError): result.append(None)
    return result

def extract(gates, start, max_span, max_wires, max_gates, occupied, stats):
    anchor=gates[start]
    if anchor is None or anchor.op!="CCX" or start in occupied:
        return None
    active=set(anchor.q)
    selected=[start]
    skipped=[]
    end=min(len(gates),start+max_span)
    for k in range(start+1,end):
        g=gates[k]
        if k in occupied:break
        if g is None:
            stats["parse_barrier"]+=1
            break
        touched=set(g.q)
        if not (touched & active):
            skipped.append(k)
            continue
        if g.op not in OPS:
            stats["semantic_barrier"]+=1
            break
        if len(active | touched)>max_wires:
            stats["width_limit"]+=1
            break
        if len(selected)>=max_gates:
            stats["gate_limit"]+=1
            break
        active.update(touched)
        selected.append(k)
        # Previously skipped gates must remain disjoint from the enlarged
        # support; otherwise the slice is not safely movable.
        if any(set(gates[z].q) & active for z in skipped):
            stats["retroactive_dependency"]+=1
            selected.pop()
            break
    if len(selected)<2 or sum(gates[k].op=="CCX" for k in selected)<2:
        return None
    lo,hi=selected[0],selected[-1]
    chosen=set(selected)
    # Fail closed: every omitted line inside the interval must parse and
    # commute by DISJOINT SUPPORT with every selected gate.
    for k in range(lo,hi+1):
        if k in chosen:continue
        g=gates[k]
        if g is None or set(g.q)&active:
            stats["unsafe_gap"]+=1
            return None
    return selected,sorted(active)

def run(source,out,max_span,max_wires,max_gates,max_anchors,max_proofs,backend,apply):
    raw=source.read_bytes()
    lines=raw.decode("utf-8").splitlines(keepends=True)
    gates=parse_lines(lines)
    tables={n:dictionary(n) for n in range(3,max_wires+1)}
    stats=Counter()
    occupied=set()
    hits=[]
    proofs=0
    for start,g in enumerate(gates):
        if stats["anchors_scanned"]>=max_anchors or proofs>=max_proofs:break
        if g is None or g.op!="CCX":continue
        stats["anchors_scanned"]+=1
        result=extract(gates,start,max_span,max_wires,max_gates,occupied,stats)
        if result is None:continue
        selected,wires=result
        stats["valid_slices"]+=1
        region=[gates[k] for k in selected]
        index={w:i for i,w in enumerate(wires)}
        local=[Gate(g.op,tuple(index[q] for q in g.q)) for g in region]
        target=tuple(range(1<<len(wires)))
        for gate in local:target=apply_perm(target,gate)
        old_ccx=sum(g.op=="CCX" for g in region)
        replacement=find_replacement(target,tables[len(wires)],old_ccx)
        if replacement is None:continue
        stats["synthesis_hits"]+=1
        translated=[Gate(g.op,tuple(wires[q] for q in g.q)) for g in replacement]
        proofs+=1
        try:proof=prove(region,translated,max_wires=max_wires,backend=backend)
        except Exception as exc:
            stats["proof_errors"]+=1
            if stats["proof_errors"]<=3:print("K208_PROOF_ERROR",repr(exc),flush=True)
            continue
        if proof.get("status")!="EXACT":
            stats["proof_rejected"]+=1
            continue
        event={
            "first_line":selected[0]+1,"last_line":selected[-1]+1,
            "selected_lines":[k+1 for k in selected],
            "wires":wires,"ccx_before":old_ccx,
            "ccx_after":sum(g.op=="CCX" for g in replacement),
            "replacement":[g.text().strip() for g in translated],
            "proof":"EXACT",
        }
        hits.append((selected,translated,event))
        occupied.update(range(selected[0],selected[-1]+1))
        stats["exact_rewrites"]+=1
        print("K208_HIT",json.dumps(event),flush=True)
    output=list(lines)
    if apply:
        # Move slice replacement to the first selected line; leave every
        # skipped gate in its original position. Disjointness is proven above.
        for selected,replacement,_ in hits:
            first=selected[0]
            ending="\r\n" if "\r\n" in lines[first] else "\n"
            output[first]="".join(g.text().rstrip("\r\n")+ending for g in replacement)
            for k in selected[1:]:output[k]=""
    candidate="".join(output).encode("utf-8")
    out.mkdir(parents=True,exist_ok=True)
    report={
        "source":str(source),
        "source_sha256":hashlib.sha256(raw).hexdigest(),
        "candidate_sha256":hashlib.sha256(candidate).hexdigest(),
        "parameters":{"max_span":max_span,"max_wires":max_wires,
                      "max_gates":max_gates,"max_anchors":max_anchors,
                      "max_proofs":max_proofs},
        "dictionary_sizes":{str(n):len(v) for n,v in tables.items()},
        "counts":dict(stats),"proofs_attempted":proofs,
        "verified_opportunities":len(hits),
        "ccx_removed":sum(e["ccx_before"]-e["ccx_after"] for _,_,e in hits) if apply else 0,
        "applied":apply,"events":[e for _,_,e in hits],
        "official_verified":False,
        "limitations":"Only disjoint-gap movable slices; <=4 wires, depth-4 MITM."
    }
    (out/"report.json").write_text(json.dumps(report,indent=2)+"\n")
    if apply:(out/"candidate.kmx").write_bytes(candidate)
    print("K208_SUMMARY",json.dumps({k:v for k,v in report.items() if k!="events"}),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--max-span",type=int,default=512)
    p.add_argument("--max-wires",type=int,choices=(3,4),default=4)
    p.add_argument("--max-gates",type=int,default=24)
    p.add_argument("--max-anchors",type=int,default=1090)
    p.add_argument("--max-proofs",type=int,default=100)
    p.add_argument("--backend",choices=("python","cython"),default="cython")
    p.add_argument("--apply",action="store_true")
    a=p.parse_args()
    if min(a.max_span,a.max_gates)<2 or min(a.max_anchors,a.max_proofs)<1:
        p.error("invalid limits")
    run(a.source,a.out,a.max_span,a.max_wires,a.max_gates,
        a.max_anchors,a.max_proofs,a.backend,a.apply)
if __name__=="__main__":main()
