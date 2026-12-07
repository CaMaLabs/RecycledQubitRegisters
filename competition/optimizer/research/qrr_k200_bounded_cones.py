"""Bounded 8/10-wire nonlinear-region search with fail-closed exact proofs.

Conservative rewrite: cancel identical self-inverse CCX/CSWAP gates when
all intervening gates act on disjoint wires. This is a guaranteed commuting
template, not a general Boolean resynthesizer. Candidate is also independently
checked against the complete local basis and phase using core.prove.
"""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from competition.optimizer.autonomous.core import parse, prove

NONLINEAR = {"CCX", "CSWAP"}
SUPPORTED = {"X","CX","CCX","CSWAP","SWAP","Z","CZ","CCZ",
             "S","S_DAG","T","T_DAG","Z_POW"}

def read_source(path):
    raw = path.read_bytes()
    lines = raw.decode("utf-8").splitlines(keepends=True)
    gates = [parse(line) for line in lines]
    return raw, lines, gates

def analyze(path, out, max_wires, max_span, max_proofs, backend, apply):
    raw, lines, gates = read_source(path)
    stats = Counter()
    events = []
    selected = []
    proofs = 0
    occupied = set()
    # Each search interval contains complete source lines; a line that cannot
    # be parsed is a hard barrier. No gate may be dropped or reordered silently.
    for i, first in enumerate(gates):
        if first is None or first.op not in NONLINEAR:
            continue
        stats["nonlinear_anchors"] += 1
        wires = set(first.q)
        for j in range(i+1, min(len(gates), i+max_span)):
            g = gates[j]
            if g is None or g.op not in SUPPORTED:
                stats["barriers"] += 1
                break
            wires.update(g.q)
            if len(wires) > max_wires:
                stats["width_limits"] += 1
                break
            if g.op not in NONLINEAR:
                continue
            stats["bounded_nonlinear_pairs"] += 1
            if g != first:
                continue
            # Exact identity: U * D * U = D if U^2=I and every gate in
            # D acts on wires disjoint from U. Includes diagonal phases.
            middle = gates[i+1:j]
            if any(set(x.q) & set(first.q) for x in middle):
                stats["overlapping_middle"] += 1
                continue
            if any(k in occupied for k in range(i,j+1)):
                stats["overlapping_rewrite"] += 1
                continue
            before = gates[i:j+1]
            after = middle
            stats["cancellation_candidates"] += 1
            if proofs >= max_proofs:
                stats["proof_limit"] += 1
                break
            proofs += 1
            result = prove(before,after,max_wires=max_wires,backend=backend)
            if result.get("status") != "EXACT":
                stats["rejected_proofs"] += 1
                continue
            selected.append((i,j))
            occupied.update((i,j))
            events.append({"start_line":i+1,"end_line":j+1,
                           "op":first.op,"wires":sorted(wires),
                           "basis_states":result.get("basis_states"),
                           "proof_status":"EXACT"})
            stats["exact_rewrites"] += 1
            stats["ccx_removed"] += 2 if first.op=="CCX" else 0
            stats["cswap_removed"] += 2 if first.op=="CSWAP" else 0
            break
        if proofs >= max_proofs:
            break
    candidate = list(lines)
    if apply:
        for i,j in selected:
            candidate[i] = ""
            candidate[j] = ""
    candidate_bytes = "".join(candidate).encode("utf-8")
    out.mkdir(parents=True,exist_ok=True)
    report = {
        "source":str(path),
        "source_sha256":hashlib.sha256(raw).hexdigest(),
        "candidate_sha256":hashlib.sha256(candidate_bytes).hexdigest(),
        "max_wires":max_wires,"max_span":max_span,"proofs_attempted":proofs,
        "applied":bool(apply),
        "counts":dict(stats),"events":events,
        "official_verified":False,
        "scope":"Conservative bounded commuting cancellation only; not general nonlinear resynthesis."
    }
    (out/"report.json").write_text(json.dumps(report,indent=2)+"\n")
    if apply:
        (out/"candidate.kmx").write_bytes(candidate_bytes)
    print("BOUNDED_CONE_SUMMARY",json.dumps({k:v for k,v in report.items() if k!="events"}),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--max-wires",type=int,choices=range(3,11),metavar="3..10",default=8)
    p.add_argument("--max-span",type=int,default=256)
    p.add_argument("--max-proofs",type=int,default=1000)
    p.add_argument("--backend",choices=("python","cython"),default="cython")
    p.add_argument("--apply",action="store_true",
                   help="Write verified candidate.kmx; default is diagnostics only")
    a=p.parse_args()
    if a.max_span<2 or a.max_proofs<1:p.error("invalid limits")
    analyze(a.source,a.out,a.max_wires,a.max_span,a.max_proofs,a.backend,a.apply)

if __name__=="__main__":main()
