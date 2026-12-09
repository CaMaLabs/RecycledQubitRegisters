"""K207: exact permutation meet-in-the-middle resynthesis on <=4 wires.

Builds a bounded dictionary of X/CX/SWAP/CCX permutations (depth <=2),
then combines two halves to find exact replacements of length <=4.
Every input basis state is included, including dirty ancillas. Only
strict CCX reductions are accepted. Phase/unknown gates are barriers.
This is a small-region feasibility experiment, not general synthesis.
"""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from competition.optimizer.autonomous.core import Gate, parse, prove

OPS=("X","CX","SWAP","CCX")
def alphabet(n):
    g=[]
    for a in range(n):g.append(Gate("X",(a,)))
    for a in range(n):
        for b in range(n):
            if a!=b:g.append(Gate("CX",(a,b)))
    for a in range(n):
        for b in range(a+1,n):g.append(Gate("SWAP",(a,b)))
    for a in range(n):
        for b in range(a+1,n):
            for t in range(n):
                if t not in (a,b):g.append(Gate("CCX",(a,b,t)))
    return g

def apply_perm(p,g):
    out=[]
    for v in p:
        q=g.q
        if g.op=="X":v^=1<<q[0]
        elif g.op=="CX":v^=((v>>q[0])&1)<<q[1]
        elif g.op=="SWAP":
            d=((v>>q[0])^(v>>q[1]))&1
            v^=(d<<q[0])|(d<<q[1])
        elif g.op=="CCX":v^=(((v>>q[0])&(v>>q[1]))&1)<<q[2]
        else:raise ValueError(g.op)
        out.append(v)
    return tuple(out)

def compose(a,b):
    # a and b map basis index to output; first a, then b
    return tuple(b[x] for x in a)

def inv(p):
    r=[0]*len(p)
    for i,x in enumerate(p):r[x]=i
    return tuple(r)

def dictionary(n,depth=2):
    identity=tuple(range(1<<n))
    gates=alphabet(n)
    # Keep minimum (CCX count, total gates, lexical order) for each permutation.
    best={identity:(0,())}
    frontier={identity:(0,())}
    for _ in range(depth):
        new={}
        for p,(ccx,seq) in frontier.items():
            for g in gates:
                nxt=apply_perm(p,g)
                nc=ccx+(g.op=="CCX")
                ns=seq+(g,)
                prev=best.get(nxt)
                if prev is None or (nc,len(ns))<(prev[0],len(prev[1])):
                    best[nxt]=(nc,ns)
                    new[nxt]=(nc,ns)
        frontier=new
    return best

def find_replacement(target,table,max_ccx):
    # If target == compose(left,right), right == compose(inv(left),target).
    choice=None
    for left,(cl,sl) in table.items():
        right=compose(inv(left),target)
        found=table.get(right)
        if found is None:continue
        cr,sr=found
        if cl+cr>=max_ccx:continue
        candidate=sl+sr
        key=(cl+cr,len(candidate))
        if choice is None or key<choice[0]:
            choice=(key,candidate)
    return None if choice is None else choice[1]

def run(source,out,max_wires,max_span,max_windows,max_proofs,backend,apply):
    raw=source.read_bytes()
    lines=raw.decode("utf-8").splitlines(keepends=True)
    gates=[]
    for line in lines:
        try:gates.append(parse(line))
        except (ValueError,TypeError):gates.append(None)
    tables={n:dictionary(n) for n in range(2,max_wires+1)}
    stats=Counter()
    hits=[]
    occupied=set()
    proofs=0
    for start in range(len(gates)):
        if stats["windows_scanned"]>=max_windows:break
        stats["windows_scanned"]+=1
        if start in occupied:continue
        region=[]
        support=set()
        for end in range(start,min(len(gates),start+max_span)):
            g=gates[end]
            if g is None or g.op not in OPS:
                stats["barrier"]+=1
                break
            support.update(g.q)
            if len(support)>max_wires:
                stats["width_limit"]+=1
                break
            region.append(g)
            if len(region)<2 or sum(x.op=="CCX" for x in region)<2:
                continue
            if any(k in occupied for k in range(start,end+1)):break
            wires=sorted(support)
            if len(wires)<2:continue
            idx={w:i for i,w in enumerate(wires)}
            local=[Gate(x.op,tuple(idx[q] for q in x.q)) for x in region]
            target=tuple(range(1<<len(wires)))
            for x in local:target=apply_perm(target,x)
            stats["eligible_regions"]+=1
            candidate=find_replacement(target,tables[len(wires)],sum(x.op=="CCX" for x in region))
            if candidate is None:continue
            stats["synthesis_hits"]+=1
            if proofs>=max_proofs:break
            translated=[Gate(x.op,tuple(wires[q] for q in x.q)) for x in candidate]
            proofs+=1
            try:result=prove(region,translated,max_wires=max_wires,backend=backend)
            except Exception as exc:
                stats["proof_errors"]+=1
                if stats["proof_errors"]<=3:print("K207_PROOF_ERROR",repr(exc),flush=True)
                continue
            if result.get("status")!="EXACT":
                stats["proof_rejected"]+=1
                continue
            hits.append((start,end+1,translated,{
                "start_line":start+1,"end_line":end+1,
                "wires":wires,
                "ccx_before":sum(x.op=="CCX" for x in region),
                "ccx_after":sum(x.op=="CCX" for x in candidate),
                "replacement":[x.text().strip() for x in translated],
                "proof":"EXACT"}))
            occupied.update(range(start,end+1))
            stats["exact_rewrites"]+=1
            break
        if proofs>=max_proofs:break
    output=list(lines)
    if apply:
        for s,e,rep,_ in sorted(hits,key=lambda x:x[0],reverse=True):
            ending="\r\n" if "\r\n" in "".join(lines[s:e]) else "\n"
            output[s:e]=[x.text().rstrip("\r\n")+ending for x in rep]
    candidate_bytes="".join(output).encode("utf-8")
    out.mkdir(parents=True,exist_ok=True)
    report={"source":str(source),
        "source_sha256":hashlib.sha256(raw).hexdigest(),
        "candidate_sha256":hashlib.sha256(candidate_bytes).hexdigest(),
        "parameters":{"max_wires":max_wires,"max_span":max_span,
                      "max_windows":max_windows,"max_proofs":max_proofs},
        "dictionary_sizes":{str(n):len(t) for n,t in tables.items()},
        "counts":dict(stats),"proofs_attempted":proofs,
        "verified_opportunities":len(hits),
        "ccx_removed":sum(h[3]["ccx_before"]-h[3]["ccx_after"] for h in hits) if apply else 0,
        "applied":apply,"events":[h[3] for h in hits],
        "official_verified":False,
        "limitations":"Depth-4 MITM, <=4 wires, contiguous classical reversible gates only."}
    (out/"report.json").write_text(json.dumps(report,indent=2)+"\n")
    if apply:(out/"candidate.kmx").write_bytes(candidate_bytes)
    print("K207_SUMMARY",json.dumps({k:v for k,v in report.items() if k!="events"}),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--max-wires",type=int,choices=(3,4),default=4)
    p.add_argument("--max-span",type=int,default=24)
    p.add_argument("--max-windows",type=int,default=20000)
    p.add_argument("--max-proofs",type=int,default=100)
    p.add_argument("--backend",choices=("python","cython"),default="cython")
    p.add_argument("--apply",action="store_true")
    a=p.parse_args()
    if a.max_span<2 or a.max_windows<1 or a.max_proofs<1:p.error("invalid limits")
    run(a.source,a.out,a.max_wires,a.max_span,a.max_windows,a.max_proofs,a.backend,a.apply)
if __name__=="__main__":main()
