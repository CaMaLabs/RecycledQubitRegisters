"""Extract nonlinear dependency cones and repeated CCX products from KMX circuits.

Diagnostic stage only: no circuit rewrites or unverified equivalence claims.
Tracks SSA-like versions of each wire, preserving dependencies across nonadjacent
gates and recording the support of every nonlinear product.
"""
import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from competition.optimizer.autonomous.core import parse

def gate_lines(path):
    for line_no, line in enumerate(path.read_text().splitlines(), 1):
        try:
            parsed = parse([line + "\n"])
        except (ValueError, TypeError):
            continue
        for gate in parsed:
            yield line_no, gate

def analyze(path, max_cones, max_nodes):
    raw = path.read_bytes()
    versions = {}
    nodes = []
    ccx = []
    signatures = Counter()
    consumers = defaultdict(list)
    def root(w):
        if w not in versions:
            nid = len(nodes)
            nodes.append({"kind":"input","wire":w,"parents":[],"line":0,"support":[w]})
            versions[w] = nid
        return versions[w]
    def make(kind, wire, parents, line):
        nid = len(nodes)
        support = sorted(set().union(*(nodes[p]["support"] for p in parents)))
        nodes.append({"kind":kind,"wire":wire,"parents":parents,"line":line,"support":support})
        for p in parents: consumers[p].append(nid)
        versions[wire] = nid
        return nid
    unsupported = Counter()
    counts = Counter()
    for line, g in gate_lines(path):
        op = g.op.upper()
        q = tuple(g.q)
        counts[op] += 1
        if op == "X":
            make(op,q[0],[root(q[0])],line)
        elif op == "CX":
            make(op,q[1],[root(q[1]),root(q[0])],line)
        elif op == "CCX":
            a,b,t = q
            na,nb,nt = root(a),root(b),root(t)
            # Canonical versioned product: valid even when the control wires
            # are overwritten between otherwise similar CCX instructions.
            key = tuple(sorted((na,nb)))
            signatures[key] += 1
            product = len(nodes)
            support = sorted(set(nodes[na]["support"]) | set(nodes[nb]["support"]))
            nodes.append({"kind":"AND","wire":None,"parents":[na,nb],
                          "line":line,"support":support})
            consumers[na].append(product)
            consumers[nb].append(product)
            make(op,t,[nt,product],line)
            ccx.append({"line":line,"controls":[a,b],"target":t,
                        "product_node":product,"product_key":key,
                        "support":support})
        elif op == "SWAP":
            a,b=q
            na,nb=root(a),root(b)
            make(op,a,[nb],line)
            make(op,b,[na],line)
        elif op in ("Z","CZ","CCZ","S","SDG","T","TDG","H"):
            # Phase/non-classical gates are barriers. Do not claim that
            # classical SSA dependencies pass through them exactly.
            for w in q:
                make("BARRIER:"+op,w,[root(w)],line)
            unsupported[op] += 1
        else:
            for w in q:
                make("UNKNOWN:"+op,w,[root(w)],line)
            unsupported[op] += 1

        if len(nodes)>max_nodes:
            raise RuntimeError("node limit exceeded; raise --max-nodes")

    # Trace each product's transitive dependency cone, including earlier
    # nonlinear products. Bound output volume but not traversal depth.
    ranked = []
    for item in ccx:
        start = item["product_node"]
        seen=set()
        stack=[start]
        nonlinear=[]
        while stack:
            nid=stack.pop()
            if nid in seen:continue
            seen.add(nid)
            node=nodes[nid]
            if node["kind"]=="AND":nonlinear.append(nid)
            stack.extend(node["parents"])
        ranked.append({
            "line":item["line"],"target":item["target"],
            "controls":item["controls"],"support_wires":len(item["support"]),
            "dependency_nodes":len(seen),"nonlinear_products":len(nonlinear),
            "reused_product":signatures[item["product_key"]]>1,
            "product_consumers":len(consumers[start])
        })
    ranked.sort(key=lambda x:(-x["nonlinear_products"],-x["dependency_nodes"],x["line"]))
    repeated=[{"control_version_nodes":list(k),"occurrences":v}
              for k,v in signatures.most_common() if v>1]
    return {
        "source":str(path),"source_sha256":hashlib.sha256(raw).hexdigest(),
        "gate_counts":dict(counts),"ssa_nodes":len(nodes),
        "ccx_count":len(ccx),"unique_control_products":len(signatures),
        "repeated_control_products":len(repeated),
        "potential_repeated_product_occurrences":sum(x["occurrences"]-1 for x in repeated),
        "phase_or_unknown_gate_counts":dict(unsupported),
        "caveat":"SSA support is structural, not an exact Boolean ANF; phase gates are barriers. No circuit rewrite or proof performed.",
        "top_cones":ranked[:max_cones],"repeated_products":repeated[:max_cones],
        "official_verified":False
    }

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source",required=True,type=Path)
    ap.add_argument("--out",required=True,type=Path)
    ap.add_argument("--max-cones",type=int,default=100)
    ap.add_argument("--max-nodes",type=int,default=2000000)
    args=ap.parse_args()
    report=analyze(args.source,args.max_cones,args.max_nodes)
    args.out.mkdir(parents=True,exist_ok=True)
    (args.out/"report.json").write_text(json.dumps(report,indent=2)+"\n")
    print("CONE_SUMMARY",json.dumps({k:v for k,v in report.items() if k not in ("top_cones","repeated_products")}),flush=True)

if __name__=="__main__":main()
