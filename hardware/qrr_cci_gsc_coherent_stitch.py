"""CCI compact public-rank state conditioning and held-out retention selection.
The only lookup expansion is the public rank/interval/wheel bijection (small
bounded rank width); quotient bits are derived symbolically from carry nodes.
No factor predicates or factor success enter training/selection.
"""
import math,os,json
from pathlib import Path
from datetime import datetime,timezone
from collections import Counter,defaultdict
from qiskit import QuantumCircuit,ClassicalRegister,qpy
from qiskit.circuit.library import RCCXGate
from qiskit.quantum_info import Statevector
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission
from qrr_hardware_provenance import snapshot,attach,sha256
from qrr_cci_topology_carry_reuse import decode,native_stats
import qrr_cci_gsc_public_prior as pp
import qrr_cci_gsc_carried_frame as frame
import qrr_cci_gsc_terminal_boundary as terminal
import qrr_cci_gsc_cabr_stitched as stitched
import qrr_cci_conditioning_metrics as metrics
rec=frame.rec;topo=frame.topo
OUT=Path('results/real_qpu/cci_gsc_coherent_stitch')
TRAIN=256;HOLD=512;CAP=frame.CAP;TWO_CAP=frame.TWO_CAP;DEPTH_CAP=frame.DEPTH_CAP
RANK_CAP=6
# Public inputs fixed before any outcome is examined. Include broad-wheel
# groups that previously failed native caps, a near-square and a wider case.
SPECS=[(1591,6,'broad_wheel'),(5293,7,'balanced_wheel'),(5293,7,'broad_wheel'),(8051,7,'broad_wheel'),(17947,8,'balanced_wheel'),(17947,8,'broad_wheel'),(101617,9,'balanced_wheel'),(101617,9,'broad_wheel')]
def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')

class RankInterval:
    def __init__(self,count):
        self.size=count;self.m=max(1,(count-1).bit_length())
    def fixed(self):return (1,0) if self.size==1 else (0,0)
    def prefix(self,bits,prefix):
        r=self.m-bits;lo=prefix<<r;hi=((prefix+1)<<r)-1
        return max(0,min(hi,self.size-1)-lo+1)

def rank_prepare(count):
    # Low bits are independent whenever the cardinality is even. Do not
    # re-synthesize the same conditional H under every high-bit prefix.
    r=max(1,(count-1).bit_length());c=QuantumCircuit(r)
    if count==1:return c
    trailing=(count&-count).bit_length()-1
    if trailing:c.h(range(trailing))
    high=count>>trailing
    if high>1:
        z=pp.prepare(RankInterval(high))
        c.compose(z,qubits=range(trailing,r),inplace=True)
    return c

def public_select(p,k):
    """kth allowed public integer by prefix counts. Extension to unused
    rank words uses kth disallowed integer, making whole mapping injective.
    """
    allow=k<p.size
    goal=k if allow else k-p.size
    lo=0;hi=(1<<p.m)-1
    while lo<hi:
        mid=(lo+hi)//2;count=p.count(0,mid)
        if not allow:count=mid+1-count
        if count>goal:hi=mid
        else:lo=mid+1
    return lo

def public_inverse(p,x,r):
    a=p.count(0,x)
    k=a-1 if p.supports(x) else p.size+x-a
    return k if 0<=k<1<<r else 0

def anf_public(values,r,outbits):
    """Bounded Moebius expansion of PUBLIC rank map only, no factors tested."""
    a=list(values);assert len(a)==1<<r
    for i in range(r):
        for x in range(1<<r):
            if x>>i&1:a[x]^=a[x^(1<<i)]
    return [frozenset(k for k,v in enumerate(a) if v>>j&1) for j in range(outbits)]

def quotient_in_rank(N,w,pmaps):
    # Symbolic substitution in the existing reversible carry DAG. No
    # quotient truth-table enumeration and no search for correct factors.
    g,q,_=stitched.quotient_graph(N,w,2)
    v={0:frozenset(),1:frozenset((0,)),**{i+2:x for i,x in enumerate(pmaps)}}
    for k in g.reachable(q):
        op,args=g.nodes[k];s=set()
        if op=='xor':
            for a in args:s.symmetric_difference_update(v[a])
        else:
            for a in v[args[0]]:
                for b in v[args[1]]:s.symmetric_difference_update((a|b,))
        v[k]=frozenset(s)
    return list(v[x] for x in q[1:])

def support_simplify(polys,r,count,strip):
    # An indicator of any excluded rank word is identically zero on the
    # prepared support. Add these polynomials only by gate-cost proxy.
    # Never use product equality or factor labels. Invalid-rank shots are
    # still counted and decoded by a defined reversible circuit.
    missing=list(range(count,1<<r))
    if not missing or len(missing)>4:return polys
    deltas=[]
    for x in missing:
        a={0}
        for j in range(r):
            if x>>j&1:a={k|(1<<j) for k in a}
            else:a=a^{k|(1<<j) for k in a}
        deltas.append(frozenset(a))
    shifts=[frozenset()]
    for a in deltas:shifts += [b^a for b in shifts]
    def proxy(a):return (sum(rec.gate_proxy(k.bit_count(),False) for k in a if not strip or k.bit_count()>1),len(a),tuple(sorted(a)))
    return [min((a^b for b in shifts),key=proxy) for a in polys]

def synth(polys,controls,data,relative=True):
    items=[(a,j) for j,d in enumerate(polys) for a in sorted(d)]
    _,left,groups=rec.factor_items(items,controls,False,True)
    c=rec.synth_items(controls,data,0,left,groups,False)
    return terminal.terminal_lower(c) if relative else c

def checkpoint_plan(polys,r,cap):
    """Choose shared nonlinear subset checkpoints by native CX proxy.
    The rank-to-quotient function is unchanged. All cached conjunctions are
    coherently uncomputed, with scratch recycled across sibling blocks.
    """
    outputs=defaultdict(list)
    for j,a in enumerate(polys):
        for k in a:outputs[k].append(j)
    masks=sorted(outputs)
    def parent(k,cached):
        return max((x for x in cached if x!=k and x&k==x),key=lambda x:(x.bit_count(),-x),default=0)
    def cost(cached):
        total=0
        for k in cached:
            p=parent(k,cached)
            total+=6*(k.bit_count()-p.bit_count()-(p==0))
        for k in masks:
            p=k if k in cached else parent(k,cached)
            n=(k^p).bit_count()+bool(p)
            total+=len(outputs[k])*(0 if n==0 else 1 if n==1 else 3*(2*n-3))
        return total
    cached=set()
    candidates=[k for k in range(1,1<<r) if k.bit_count()>=2 and any(m&k==k for m in masks)]
    while len(cached)<cap:
        choices=[(cost(cached|{k}),k) for k in candidates if k not in cached]
        if not choices:break
        v,k=min(choices)
        if v>=cost(cached):break
        cached.add(k)
    return outputs,cached,parent,cost(cached)

def checkpoint_synth(polys,r,data,cap,exact=False):
    outputs,cached,parent,score=checkpoint_plan(polys,r,cap)
    children=defaultdict(list);terms=defaultdict(list)
    for k in sorted(cached):children[parent(k,cached)].append(k)
    for k in sorted(outputs):terms[k if k in cached else parent(k,cached)].append(k)
    # At most r-1 conjunction scratch qubits are live at any point.
    def live(k,depth):
        local=max([depth]+[depth+max(0,(m^k).bit_count()+bool(k)-2) for m in terms[k]])
        for child in children[k]:
            nxt=depth+(child^k).bit_count()+bool(k)-1
            local=max(local,live(child,nxt))
        return local
    c=QuantumCircuit(data+live(0,0))
    def wires(mask):return [i for i in range(r) if mask>>i&1]
    def chain(ctrl,offset,target=None):
        if not ctrl:
            c.x(target);return [],target
        if len(ctrl)==1:
            if target is not None:c.cx(ctrl[0],target)
            return [],ctrl[0]
        made=[];a=ctrl[0]
        for i,b in enumerate(ctrl[1:]):
            t=target if target is not None and i==len(ctrl)-2 else data+offset+i
            if exact:c.ccx(a,b,t)
            else:c.append(RCCXGate(),[a,b,t])
            if t!=target:made.append([a,b,t])
            a=t
        return made,a
    def undo(made):
        for triple in reversed(made):
            if exact:c.ccx(*triple)
            else:c.append(RCCXGate().inverse(),triple)
    def visit(k,wire,depth):
        for m in terms[k]:
            ctrl=([wire] if k else [])+wires(m^k)
            for j in outputs[m]:
                made,_=chain(ctrl,depth,r+j);undo(made)
        for child in children[k]:
            ctrl=([wire] if k else [])+wires(child^k)
            made,t=chain(ctrl,depth)
            visit(child,t,depth+len(made));undo(made)
    visit(0,None,0)
    return c,dict(checkpoint_masks=sorted(cached),checkpoint_cx_proxy=score,checkpoint_cap=cap)

def maskpoly(a):
    return sum(1<<k for k in a)

def polyset(v):
    out=[]
    while v:
        b=v&-v;out.append(b.bit_length()-1);v^=b
    return frozenset(out)

def support_indicators(r,count):
    if not 0<(1<<r)-count<=4:return [frozenset()]
    shifts=[frozenset()]
    for x in range(count,1<<r):
        a={0}
        for j in range(r):
            if x>>j&1:a={k|(1<<j) for k in a}
            else:a=a^{k|(1<<j) for k in a}
        shifts += [b^frozenset(a) for b in shifts]
    return shifts

def rowops_from_labels(labels):
    # Gaussian row operations: construct exactly the selected invertible
    # output coordinate system; never discard a physical output rail.
    rows=list(labels);ops=[];n=len(rows)
    def add(a,b):rows[b]^=rows[a];ops.append((a,b))
    for i in range(n):
        j=next(j for j in range(i,n) if rows[j]>>i&1)
        if j!=i:add(i,j);add(j,i);add(i,j)
        for j in range(n):
            if j!=i and rows[j]>>i&1:add(i,j)
    assert rows==[1<<i for i in range(n)]
    return list(reversed(ops))

def span_basis(polys,r,shifts):
    """Exact minimum-weight independent row basis with public support
    equivalence. Labels are independent in the FULL output space, so
    even incorrect hardware words retain a bijective decoder.
    """
    n=len(polys);assert n<=15
    # Enumerate bounded output combinations, not candidate factors.
    weights=[0 if k.bit_count()<2 else 3*(2*k.bit_count()-3) for k in range(1<<r)]
    aff=sum(1<<k for k in range(1<<r) if k.bit_count()<2)
    sh=[maskpoly(a) for a in shifts];p=[maskpoly(a) for a in polys]
    vals=[0]*(1<<n);rank=[]
    from functools import lru_cache
    @lru_cache(None)
    def cost(v):
        c=0
        while v:
            k=v&-v;c+=weights[k.bit_length()-1];v^=k
        return c
    for x in range(1,1<<n):
        b=x&-x;v=vals[x^b]^p[b.bit_length()-1];vals[x]=v
        c,u=min((cost((v^d)&~aff),v^d) for d in sh)
        rank.append((c,x,u))
    piv={};selected=[];ds=[]
    for c,x,u in sorted(rank):
        z=x
        while z and z.bit_length() in piv:z^=piv[z.bit_length()]
        if not z:continue
        piv[z.bit_length()]=z;selected.append(x);ds.append(polyset(u))
        if len(selected)==n:break
    assert len(selected)==n
    return ds,rowops_from_labels(selected)

def parity_group_plan(polys,r):
    left=[set(a) for a in polys];groups=[]
    def cost(k):return 3*(2*k.bit_count()-3) if k.bit_count()>=2 else k.bit_count()
    while True:
        options=[]
        for j,p in enumerate(left):
            for common in range(1,1<<r):
                rem=[i for i in range(r) if not common>>i&1 and (common|(1<<i)) in p]
                const=common in p
                if not rem or len(rem)+const<2:continue
                ts=[common|(1<<i) for i in rem]+([common] if const else [])
                gain=sum(cost(t) for t in ts)-cost(common|(1<<rem[0]))-2*(len(rem)-1)
                if gain>0:options.append((gain,-common,-j,rem,const,ts))
        if not options:break
        _,c,j,rem,const,ts=max(options,key=lambda x:x[:3])
        groups.append((-c,-j,rem,const));left[-j].difference_update(ts)
    return [frozenset(a) for a in left],groups

def parity_product_synth(polys,r,data,cap):
    left,groups=parity_group_plan(polys,r)
    u,md=checkpoint_synth(left,r,data,cap)
    scratch=max(u.num_qubits-data,max((max(0,c.bit_count()-1) for c,_,_,_ in groups),default=0))
    q=QuantumCircuit(data+scratch);q.compose(u,qubits=range(u.num_qubits),inplace=True)
    for c,j,rem,const in groups:
        pivot=rem[0]
        for i in rem[1:]:q.cx(i,pivot)
        if const:q.x(pivot)
        ctrl=[k for k in range(r) if c>>k&1]+[pivot];chain=[]
        a=ctrl[0]
        for i,b in enumerate(ctrl[1:]):
            t=r+j if i==len(ctrl)-2 else data+i
            q.append(RCCXGate(),[a,b,t])
            if t!=r+j:chain.append([a,b,t])
            a=t
        for triple in reversed(chain):q.append(RCCXGate().inverse(),triple)
        if const:q.x(pivot)
        for i in reversed(rem[1:]):q.cx(i,pivot)
    md['parity_product_groups']=[(c,j,rem,const) for c,j,rem,const in groups]
    return q,md

def branch_indicators(r,invalid):
    if len(invalid)>4:return [frozenset()]
    shifts=[frozenset()]
    for x in invalid:
        a={0}
        for j in range(r):
            if x>>j&1:a={k|(1<<j) for k in a}
            else:a=a^{k|(1<<j) for k in a}
        shifts += [b^frozenset(a) for b in shifts]
    return shifts

def conditional_span(polys,r,count,dc,num_selectors,restore=False,efficient=False):
    # Limit to TWO selector wires and at most FOUR affine output frames.
    # Every output wire is physically measured. No quotient evaluation or
    # factor predicate in decoding; conditional classical frames are a
    # separate readout class, not a claim of full coherent canonical output.
    from itertools import combinations
    n=len(polys);options=[]
    for selectors in combinations(range(r),num_selectors):
        selmask=sum(1<<i for i in selectors)
        free=[j for j in range(r) if j not in selectors]
        def expand(k):return sum((1<<j) for i,j in enumerate(free) if k>>i&1)
        def selword(k):return sum((1<<j) for i,j in enumerate(selectors) if k>>i&1)
        def restrict(a,b):
            v=set()
            for k in a:
                if k&selmask&~selword(b):continue
                m=sum((1<<i) for i,j in enumerate(free) if k>>j&1)
                v.symmetric_difference_update((m,))
            return frozenset(v)
        frames=[]
        for b in range(1<<num_selectors):
            v=[restrict(a,b) for a in polys]
            invalid=[k for k in range(1<<(r-num_selectors)) if (expand(k)|selword(b))>=count]
            sh=branch_indicators(r-num_selectors,invalid) if dc else [frozenset()]
            ds,ops=span_basis(v,r-num_selectors,sh)
            labels=[1<<i for i in range(n)]
            for a,t in ops:labels[t]^=labels[a]
            frames.append((ds,labels))
        def nonlin(a):return frozenset(k for k in a if k.bit_count()>1)
        def cost(a):return sum(3*(2*k.bit_count()-1) for k in a)
        # Align labels between adjacent blocks. This shares identical
        # nonlinear basis functions and reduces selector-boundary carries.
        aligned=[frames[0]]
        for b in range(1,len(frames)):
            ds,labels=frames[b];neighbors=[aligned[j][0] for j in range(b) if (j^b).bit_count()==1]
            pairs=sorted((sum(cost(nonlin(a[i])^nonlin(o)) for a in neighbors),i,j) for i in range(n) for j,o in enumerate(ds))
            used=set();perm={}
            for _,i,j in pairs:
                if i not in perm and j not in used:perm[i]=j;used.add(j)
            aligned.append(([ds[perm[i]] for i in range(n)],[labels[perm[i]] for i in range(n)]))
        joint=[]
        for j in range(n):
            v=[{expand(k) for k in nonlin(ds[j])} for ds,_ in aligned]
            for i in range(num_selectors):
                for k in range(len(v)):
                    if k>>i&1:v[k]^=v[k^(1<<i)]
            p=set()
            for k,a in enumerate(v):p.symmetric_difference_update(x|selword(k) for x in a)
            joint.append(frozenset(p))
        c,ex=checkpoint_synth(joint,r,r+n,5,exact=restore or efficient)
        cnt=c.count_ops();score=3*sum(cnt.get(k,0) for k in ('rccx','rccx_dg','rccx_inv','r','rd'))+cnt.get('cx',0)+6*cnt.get('ccx',0)
        md=[]
        for ds,labels in aligned:
            md.append(dict(affine_constant=[int(0 in d) for d in ds],
                affine_linear=[expand(sum(k for k in d if k.bit_count()==1)) for d in ds],
                output_rowops=[list(a) for a in rowops_from_labels(labels)]))
        options.append((score,selectors,c,dict(**ex,conditional_selector_bits=list(selectors),conditional_frames=md,
                conditional_frame_count=len(md),conditional_affine_decode=True,coherent_canonical_output=False,
                conditional_frame_proxy=score)))
    _,_,c,md=min(options,key=lambda a:a[:2])
    if efficient:return efficient_restore(c,md,r,n)
    if restore:
        sels=md['conditional_selector_bits']
        def toggle(ctrl,target):
            if len(ctrl)==1:c.cx(ctrl[0],target)
            elif len(ctrl)==2:c.ccx(ctrl[0],ctrl[1],target)
            else:c.mcx(ctrl,target)
        for k,f in enumerate(md['conditional_frames']):
            flips=[j for i,j in enumerate(sels) if not k>>i&1]
            for j in flips:c.x(j)
            for j,(a,b) in enumerate(zip(f['affine_linear'],f['affine_constant'])):
                if b:toggle(sels,r+j)
                for i in range(r):
                    if a>>i&1:toggle(sels+[i],r+j)
            for a,b in reversed(f['output_rowops']):toggle(sels+[r+a],r+b)
            for j in flips:c.x(j)
        md.update(conditional_affine_decode=False,coherent_canonical_output=True,
                  exact_phase_preserved=True,restoration_included=True)
    return c,md

def bit_indices(v):
    while v:
        b=v&-v;yield b.bit_length()-1;v^=b

def linear_ops(rows):
    # Exact in-place GF(2) synthesis. Unlike swaps, adding a pivot row
    # costs one operation and preserves already eliminated columns.
    n=len(rows);rows=list(rows);ops=[]
    def add(a,b):rows[b]^=rows[a];ops.append((a,b))
    for i in range(n):
        if not rows[i]>>i&1:
            j=next(j for j in range(i+1,n) if rows[j]>>i&1)
            add(j,i)
        for j in range(n):
            if j!=i and rows[j]>>i&1:add(i,j)
    assert rows==[1<<i for i in range(n)]
    return list(reversed(ops))

def apply_rows(rows,ops):
    rows=list(rows)
    for a,b in ops:rows[b]^=rows[a]
    return rows

def best_linear_ops(rows):
    n=len(rows)
    def transpose(M):return [sum((1<<j) for j in range(n) if M[j]>>i&1) for i in range(n)]
    # Compare elimination on a matrix, its transpose, and reverse wire order.
    opts=[]
    for rev in (False,True):
        perm=list(reversed(range(n))) if rev else list(range(n))
        M=[sum(1<<j for j in range(n) if rows[perm[i]]>>perm[j]&1) for i in range(n)]
        a=linear_ops(M)
        b=[(j,i) for i,j in reversed(linear_ops(transpose(M)))]
        for v in (a,b):opts.append([(perm[i],perm[j]) for i,j in v])
    for o in opts:assert apply_rows([1<<i for i in range(n)],o)==list(rows)
    return min(opts,key=lambda x:(len(x),tuple(x)))

def column_frame(polys,r,mode):
    # Columns are output vectors for arithmetic ANF terms, not factor labels.
    n=len(polys);vectors=defaultdict(int)
    for j,p in enumerate(polys):
        for m in p:vectors[m]^=1<<j
    cand=Counter()
    for m,v in vectors.items():
        if v:
            weight=(max(1,m.bit_count()-1) if mode=='degree' else 1)
            if mode=='nonlinear' and m.bit_count()<2:weight=0
            cand[v]+=weight
    order=sorted(cand,key=lambda v:(-cand[v],v.bit_count(),v))
    selected=[];pivs={}
    for v in order+[1<<i for i in range(n)]:
        x=v;label=1<<len(selected)
        while x and x.bit_length() in pivs:
            a,b=pivs[x.bit_length()];x^=a;label^=b
        if not x:continue
        pivs[x.bit_length()]=(x,label);selected.append(v)
        if len(selected)==n:break
    assert len(selected)==n
    coeff=[set() for _ in range(n)]
    for m,v in vectors.items():
        z=0;x=v
        while x:
            a,b=pivs[x.bit_length()];x^=a;z^=b
        for j in bit_indices(z):coeff[j].add(m)
    rows=[sum(1<<k for k,v in enumerate(selected) if v>>j&1) for j in range(n)]
    return [frozenset(p) for p in coeff],best_linear_ops(rows)

def bank_plan(polys,r):
    from itertools import permutations
    outputs=defaultdict(list)
    for j,p in enumerate(polys):
        for k in p:outputs[k].append(j)
    nonlinear=[k for k in outputs if k.bit_count()>=2]
    best=None
    for order in permutations(range(r)):
        nodes=set(nonlinear);parents={}
        for k in nonlinear:
            m=k
            while m.bit_count()>=2:
                bit=next(i for i in reversed(order) if m>>i&1)
                p=m^(1<<bit);parents[m]=(p,bit)
                if p.bit_count()>=2:nodes.add(p)
                m=p
        children=defaultdict(list)
        for k,(p,b) in parents.items():children[p].append((k,b))
        # A clean exact CCX directly into a single terminal output saves
        # one fanout gate; otherwise use a phase-cancelled RCCX pair.
        direct=sum(len(outputs.get(k,()))==1 and not children.get(k) for k in nodes)
        score=6*len(nodes)+sum(len(outputs.get(k,())) for k in nodes)-direct
        key=(score,max((k.bit_count() for k in nodes),default=1),order)
        if best is None or key<best[0]:best=(key,outputs,children,nodes)
    return best

def bank_synth(polys,r):
    (score,depth,order),outputs,children,nodes=bank_plan(polys,r)
    n=len(polys);data=r+n;q=QuantumCircuit(data+max(0,depth-1))
    for j in outputs.get(0,[]):q.x(r+j)
    for i in range(r):
        for j in outputs.get(1<<i,[]):q.cx(i,r+j)
    def visit(mask,wire,used):
        for k,bit in sorted(children.get(mask,())):
            outs=outputs.get(k,[])
            if len(outs)==1 and not children.get(k):q.ccx(wire,bit,r+outs[0]);continue
            aux=data+used;tr=[wire,bit,aux]
            q.append(RCCXGate(),tr)
            for j in outs:q.cx(aux,r+j)
            visit(k,aux,used+1)
            q.append(RCCXGate().inverse(),tr)
    for i in order:visit(1<<i,i,0)
    meta=dict(shared_monomial_nodes=len(nodes),monomial_order=list(order),bank_cx_proxy=score,exact_phase_preserved=True)
    return q,meta

def canonical_bank(polys,r,mode):
    candidates=[]
    modes=['identity'] if mode=='direct' else ['identity','degree','frequency','nonlinear']
    for label in modes:
        d,ops=(polys,[]) if label=='identity' else column_frame(polys,r,label)
        q,md=bank_synth(d,r)
        for a,b in ops:q.cx(r+a,r+b)
        cnt=q.count_ops();score=cnt.get('cx',0)+3*sum(cnt.get(k,0) for k in ('rccx','rccx_dg','rccx_inv','r','rd'))+6*cnt.get('ccx',0)
        candidates.append((score,label,q,dict(**md,coherent_canonical_output=True,restoration_included=True,coherent_output_frame=label,coherent_restore_cx=len(ops))))
    _,_,q,md=min(candidates,key=lambda a:a[:2]);return q,md

def affine_map(f,r,n):
    rows=[(1<<j)|(f['affine_linear'][j]<<n)|(f['affine_constant'][j]<<(n+r)) for j in range(n)]
    return apply_rows(rows,list(reversed(f['output_rowops'])))

def compose_affine(F,G,n):
    rows=[]
    for x in F:
        v=x&~((1<<n)-1)
        for i in bit_indices(x&((1<<n)-1)):v^=G[i]
        rows.append(v)
    return rows

def inverse_affine(F,n):
    A=[x&((1<<n)-1) for x in F]
    ops=best_linear_ops(A);inverse=apply_rows([1<<i for i in range(n)],list(reversed(ops)))
    B=[x&~((1<<n)-1) for x in F]
    out=[]
    for row in inverse:
        v=row
        for i in bit_indices(row):v^=B[i]
        out.append(v)
    assert compose_affine(F,out,n)==[1<<i for i in range(n)]
    return out

def efficient_restore(c,md,r,n):
    sels=md['conditional_selector_bits'];F=[affine_map(f,r,n) for f in md['conditional_frames']]
    data=r+n;size=max(c.num_qubits,data+2);q=QuantumCircuit(size);q.compose(c,qubits=range(c.num_qubits),inplace=True)
    flag=data;scratch=data+1
    def execute(M,control):
        # Transform data with an invertible linear map, then add affine terms.
        A=[x&((1<<n)-1) for x in M]
        ops=best_linear_ops(A)
        def fan(src,targets):
            if not targets:return
            if control is None:
                for t in targets:q.cx(src,t)
            elif len(targets)==1:q.ccx(control,src,targets[0])
            else:
                tri=[control,src,scratch];q.append(RCCXGate(),tri)
                for t in targets:q.cx(scratch,t)
                q.append(RCCXGate().inverse(),tri)
        i=0
        while i<len(ops):
            a,b=ops[i];ts=[r+b];i+=1
            while i<len(ops) and ops[i][0]==a:
                ts.append(r+ops[i][1]);i+=1
            fan(r+a,ts)
        for i in range(r):
            fan(i,[r+j for j,x in enumerate(M) if x>>(n+i)&1])
        for j,x in enumerate(M):
            if x>>(n+r)&1:
                if control is None:q.x(r+j)
                else:q.cx(control,r+j)
    # Multiplex relative transforms rather than separately controlling four
    # complete row-operation networks. F00 is free of selector controls.
    execute(F[0],None)
    T1=compose_affine(F[1],inverse_affine(F[0],n),n)
    execute(T1,sels[0])
    if len(sels)==2:
        T2=compose_affine(F[2],inverse_affine(F[0],n),n)
        execute(T2,sels[1])
        both=compose_affine(T2,F[1],n)
        correction=compose_affine(F[3],inverse_affine(both,n),n)
        tri=[sels[0],sels[1],flag];q.append(RCCXGate(),tri)
        execute(correction,flag);q.append(RCCXGate().inverse(),tri)
    md.update(conditional_affine_decode=False,coherent_canonical_output=True,restoration_included=True,
              exact_phase_preserved=True,restoration_method='relative_multiplexed_affine')
    return q,md

def make_rank(N,w,kind,method):
    p=pp.PublicPrior(N,w,kind)
    if not p.size:return None
    m=w-2;n=2*w-3;ri=RankInterval(p.size);r=ri.m
    if r>RANK_CAP or (method=='rank_clean' and m>RANK_CAP):return None
    if '_split2' in method and r<5:return None
    if method=='rank_encoded_split_full' and r>4:return None
    full=method.endswith('_full')
    dc=method.endswith('_dc')
    checkpoint=('_cp' in method)
    search='_cp5x' in method
    span='_span' in method
    product='_product' in method
    conditional='_split' in method
    bank='_bank' in method
    if dc and not 0<(1<<r)-p.size<=4:return None
    amap=[public_select(p,k) for k in range(1<<r)]
    assert len(set(amap))==len(amap)
    assert all(public_inverse(p,x,r)==k for k,x in enumerate(amap))
    pmaps=anf_public(amap,r,m)
    qs=quotient_in_rank(N,w,pmaps);polys=pmaps+qs
    # Controls are rank bits; canonical outputs are independent p/q wires.
    # Encoded mode removes public affine output terms while retaining every
    # measured rank word for a lossless affine decode of the joint word.
    const=[0]*n;linear=[0]*n;ops=[]
    encoded=method.startswith('rank_encoded')
    if dc and not span and not conditional:polys=support_simplify(polys,r,p.size,encoded)
    rank_ops=[];flip=0;score=None
    if bank:
        mat,extra=canonical_bank(polys,r,'direct' if '_direct' in method else 'frame')
    elif conditional:
        mat,extra=conditional_span(polys,r,p.size,dc,2 if '_split2' in method else 1,restore=method.endswith('_restore'),efficient='_relative' in method)
    elif search or span:
        opts=[]
        for a,b in [(-1,-1)]+[(a,b) for a in range(r) for b in range(r) if a!=b]:
            rows=[1<<i for i in range(r)]
            if a>=0:rows[b]^=rows[a]
            for f in (0,(1<<r)-1,*[1<<i for i in range(r)]):
                v=frame.substitute_anf(polys,rows,f)
                ds0,o=frame.output_reduce(v,True,'reduce')
                z=[frozenset(k for k in d if k.bit_count()>1) for d in ds0]
                _,_,_,cost=checkpoint_plan(z,r,5)
                opts.append((cost+2*(a>=0),a,b,f,ds0,o,rows))
        if span:
            candidates=sorted(opts,key=lambda x:x[:4])[:5]
            identity=next(a for a in opts if a[1:4]==(-1,-1,0))
            if identity not in candidates:candidates.append(identity)
            all_shifts=support_indicators(r,p.size) if dc else [frozenset()]
            exact=[]
            for _,a,b,f,_,_,rows in candidates:
                v=frame.substitute_anf(polys,rows,f)
                sh=frame.substitute_anf(all_shifts,rows,f)
                ds0,o=span_basis(v,r,sh)
                z=[frozenset(k for k in d if k.bit_count()>1) for d in ds0]
                if product:
                    q,_=parity_product_synth(z,r,r+n,5)
                else:q,_=checkpoint_synth(z,r,r+n,5)
                count=q.count_ops()
                score=3*sum(count.get(k,0) for k in ('rccx','rccx_dg','rccx_inv','r','rd'))+count.get('cx',0)+2*(a>=0)
                exact.append((score,a,b,f,ds0,o,rows))
            opts=exact
        score,a,b,flip,ds,ops,rows=min(opts,key=lambda x:x[:4])
        if a>=0:rank_ops=[(a,b)]
        const=[int(0 in d)^(frame.parity(sum(k for k in d if k.bit_count()==1)&flip)) for d in ds]
        linear=[0]*n
        for j,d in enumerate(ds):
            for k in d:
                if k.bit_count()==1:linear[j]^=rows[k.bit_length()-1]
        polys=[frozenset(k for k in d if k.bit_count()>1) for d in ds]
    elif encoded:
        ds,ops=frame.output_reduce(polys,True,'reduce')
        const=[int(0 in a) for a in ds];linear=[sum(k for k in a if k.bit_count()==1) for a in ds]
        polys=[frozenset(k for k in a if k.bit_count()>1) for a in ds]
    if not (conditional or bank):extra={}
    if conditional or bank:pass
    elif checkpoint or span:
        cap=5 if span else int(method.split('_cp')[1][0])
        if product:mat,extra=parity_product_synth(polys,r,r+n,cap)
        else:mat,extra=checkpoint_synth(polys,r,r+n,cap)
        if search or span:
            u=QuantumCircuit(mat.num_qubits)
            for a,b in rank_ops:u.cx(a,b)
            for i in range(r):
                if flip>>i&1:u.x(i)
            u.compose(mat,inplace=True)
            for i in range(r):
                if flip>>i&1:u.x(i)
            for a,b in reversed(rank_ops):u.cx(a,b)
            mat=u;extra.update(rank_frame_ops=rank_ops,rank_frame_flip=flip,rank_frame_proxy=score)
    else:mat=synth(polys,r,r+n)
    if method=='rank_clean':
        inv=anf_public([public_inverse(p,x,r) for x in range(1<<m)],m,r)
        erase=synth(inv,m,m+r)
        aux=max(mat.num_qubits-(r+n),erase.num_qubits-(m+r))
        u=QuantumCircuit(r+n+aux);u.compose(mat,qubits=range(mat.num_qubits),inplace=True)
        mapping=list(range(r,r+m))+list(range(r))+list(range(r+n,r+n+erase.num_qubits-m-r))
        u.compose(erase,qubits=mapping,inplace=True);mat=u
    prep=QuantumCircuit(r) if full else rank_prepare(p.size)
    if full:prep.h(range(r))
    c=QuantumCircuit(mat.num_qubits)
    c.compose(prep,qubits=range(r),inplace=True);c.compose(mat,inplace=True)
    md=dict(rank_bits=r,uniform_full_rank=full,rank_clean=method=='rank_clean',rank_affine=encoded,support_only_simplification=dc,
        affine_constant=const,affine_linear=linear,output_rowops=[list(x) for x in ops],**extra)
    return c,md,p,prep,mat,amap

def rank_decode(raw,md):
    r=md['rank_bits'];k=raw&((1<<r)-1);z=raw>>r
    if md.get('conditional_affine_decode'):md=md['conditional_frames'][sum(((k>>j)&1)<<i for i,j in enumerate(md['conditional_selector_bits']))]
    for j,(a,b) in enumerate(zip(md['affine_linear'],md['affine_constant'])):
        z^=(frame.parity(a&k)^b)<<j
    for a,b in reversed(md['output_rowops']):z^=((z>>a)&1)<<b
    return z,k

def rank_encode(z,k,md):
    r=md['rank_bits']
    if md.get('conditional_affine_decode'):md=md['conditional_frames'][sum(((k>>j)&1)<<i for i,j in enumerate(md['conditional_selector_bits']))]
    for a,b in md['output_rowops']:z^=((z>>a)&1)<<b
    for j,(a,b) in enumerate(zip(md['affine_linear'],md['affine_constant'])):
        z^=(frame.parity(a&k)^b)<<j
    return k|(z<<r)

def check_rank(obj,method):
    c,md,p,prep,mat,amap=obj;r=md['rank_bits'];m=p.m;n=2*p.w-3
    sv=Statevector.from_instruction(prep).data
    hits=0;full=md.get('uniform_full_rank',False);support=1<<r if full else p.size
    for k,x in enumerate(amap):
        assert abs(abs(sv[k])**2-(1/support if full or k<p.size else 0))<1e-8
        v=frame.sparse(mat,k);assert len(v)==1
        raw,z=next(iter(v.items()));assert raw<1<<(r+n) and abs(abs(z)-1)<1e-8
        if md.get('exact_phase_preserved'):assert abs(z-1)<1e-8
        word,index=rank_decode(raw,md);a=p.p0+2*x;q=p.N*pow(a,-1,1<<p.w)%(1<<p.w)
        if not md['support_only_simplification'] or k<p.size:
            assert word==x|((q>>1)<<m),(p.N,k,method,word)
        assert index==(0 if md['rank_clean'] else k)
        if (full or k<p.size) and a*q==p.N:hits+=1
    # Encoder/decoder preserve arbitrary joint raw words, not just ideal states.
    # Exhaustive at small sizes; basis plus seeded samples on larger registers.
    total=r+n
    import random
    xs=range(1<<total) if total<=15 else [0,(1<<total)-1]+[1<<i for i in range(total)]+[random.Random(917+i).randrange(1<<total) for i in range(256)]
    checks=0
    for raw in xs:
        z,k=rank_decode(raw,md)
        assert rank_encode(z,k,md)==raw
        checks+=1
    return dict(N=p.N,width=p.w,modulus_width=2*p.w,method=method,
                readout='conditional_encoded_'+str(md['conditional_frame_count']) if md.get('conditional_affine_decode') else 'encoded' if method.startswith('rank_encoded') else 'canonical',**p.info(),decoder=md,
                ideal_success=hits/support,rank_support_policy='uniform_all_rank_words' if full else 'exact_public_rank_support',rank_support_size=support,ideal_constraints_verified=True,rank_basis_checks=len(amap),joint_bijection_checks=checks,
                logical_ops=dict(c.count_ops()),prep_ops=dict(prep.count_ops()),logical_depth=c.depth(),
                measured_qubits=r+n,data_qubits=n,workspace_qubits=c.num_qubits-r-n,
                rank_bits=r,rank_retained=not md['rank_clean'],no_amplification=True)

def decode_counts(raw,s):
    result=Counter()
    if s['method']=='prefix':
        for bit,v in raw.items():result[format(frame.decode_word(int(bit,2),s['width'],s['decoder']),f"0{s['data_qubits']}b")]+=v
    else:
        for bit,v in raw.items():
            z,k=rank_decode(int(bit,2),s['decoder'])
            result[format(z,f"0{s['data_qubits']}b")]+=v
    assert sum(result.values())==sum(raw.values())
    return dict(result)
def assess(raw,s,heldout=False):
    decoded=decode_counts(raw,s)
    ret=metrics.retention(decoded,s['width'],s['N'],s['p_min'],s['p_max'],s['excluded_small_primes'])
    result=dict(s,**ret,raw_counts=raw,decoded_counts=decoded)
    if heldout:
        hits=Counter()
        for bit,v in decoded.items():
            a,b=decode(int(bit,2),s['width'])
            if a*b==s['N']:hits[f'{a}x{b}']+=v
        n=sum(hits.values());result.update(correct_pair_count=n,correct_factor_pair_counts=dict(hits),unconditional_success=n/ret['shots'])
    return result

def main():
    d=dict(experiment='CCI_GSC_coherent_stitch',research_lead='Chase Lunsford / CaMaLabs',
           utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
           comparison_note='Canonical arms preserve exact logical phase and all output wires; conditional readout is a separate baseline. Native QPU measurement does not itself verify phase coherence.',status='PREFLIGHT_PENDING',paid_runtime_authorized=False,simulator_fallback=False,no_postselection=True,
           train_shots=TRAIN,holdout_shots=HOLD,max_jobs=2,max_execution_time_seconds_per_job=CAP,
           native_twoq_cap=TWO_CAP,native_depth_cap=DEPTH_CAP,
           selection_rule='Same target/prior/readout only. Pareto frontier of native two-qubit gates and Wilson lower bound on public joint retention; allow at most 10% or three gates over minimum. Full factor success unavailable until held-out job.')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return 1
    try:
        rows=[];excluded=[]
        for N,w,kind in SPECS:
            if False: # rank-specific matched comparison
                for readout in ('encoded','canonical'):
                    obj=pp.compile_case(N,w,kind,readout)
                    if obj:
                        c,md,p,prep=obj;s=pp.validate_case(c,md,p,prep,readout)
                        s.update(method='prefix',measured_qubits=s['data_qubits'],ideal_constraints_verified=True)
                        rows.append((c,s))
            for method in ('rank_canonical_bank_direct_full','rank_canonical_bank_frame_full','rank_canonical_split_relative_full','rank_canonical_split2_relative_full','rank_encoded_split_full','rank_encoded_split2_full'):
                if w>=9 and kind=='broad_wheel' and method in ('rank_canonical_split_relative_full','rank_canonical_split2_relative_full'):continue
                obj=make_rank(N,w,kind,method)
                if obj:rows.append((obj[0],check_rank(obj,method)))
                else:excluded.append(dict(N=N,width=w,prior=kind,method=method,reason='Public rank width cap or empty domain'))
        d['ideal']=[s for _,s in rows];d['excluded']=excluded;save(d)
        print(json.dumps(dict(validation='PASS',rows=[(s['N'],s['prior'],s['method'],s['readout'],s['ideal_success']) for _,s in rows])),flush=True)
        token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
        if not token:raise RuntimeError('Missing IBM credential')
        opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
        if os.getenv('IBM_QUANTUM_INSTANCE','').strip():opts['instance']=os.getenv('IBM_QUANTUM_INSTANCE').strip()
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service)
        b=service.backend('ibm_fez')
        if b.configuration().simulator is not False or not b.status().operational:raise RuntimeError('Fez unavailable')
        assert_open_plan_submission(service,b);prov=snapshot(b,OUT,'training');d['calibration_training']=prov
        g,quality,errors=topo.backend_graph(b);pre=[];cs=[];audit=[];skipped=[]
        for c,s in rows:
            n=s['measured_qubits'];name=f"N{s['N']}_{s['prior']}_{s['method']}_{s['readout']}"
            z=c.copy();cr=ClassicalRegister(n,'meas');z.add_register(cr);z.measure(range(n),cr)
            layouts=[None] if '_relative' in s['method'] else [None]+topo.layouts(b,z,c.num_qubits,g,quality,errors)[:2];items=[]
            for layout in layouts:
                for seed in ((89,) if '_relative' in s['method'] else (89,117,2075)):
                    try:
                        pm=generate_preset_pass_manager(backend=b,optimization_level=3,seed_transpiler=seed,
                            initial_layout=list(layout) if layout is not None else None,routing_method='sabre')
                        isa=attach(pm.run(z),prov);two,depth,used=native_stats(isa);r,u=pp.risk(isa,b)
                        try:dur=float(isa.estimate_duration(b.target,unit='s'))
                        except Exception:dur=None
                        row=dict(s,name=name,seed=seed,layout=list(layout) if layout is not None else None,native_twoq=two,
                                 native_depth=depth,physical_qubits=used,calibration_gate_risk=r,unknown_gate_errors=u,
                                 estimated_duration_seconds=dur,resource_feasible=two<=TWO_CAP and depth<=DEPTH_CAP)
                        audit.append({k:v for k,v in row.items() if k!='decoder'});items.append((row,isa))
                    except Exception as e:audit.append(dict(name=name,seed=seed,reason=str(e)[:150]))
            if not items:continue
            row,isa=min(items,key=lambda a:(not a[0]['resource_feasible'],a[0]['native_twoq'],a[0]['calibration_gate_risk'],a[0]['native_depth']))
            for label,qc in [('logical',z),('native',isa)]:
                with (OUT/f'{name}_{label}.qpy').open('wb') as f:qpy.dump(qc,f)
            if row['resource_feasible']:
                pre.append(row);cs.append(isa)
                # Also test a distinct calibrated placement within the same
                # bounded gate budget on priority groups. This makes retention
                # selection apply to layout optimization, not just synthesis.
                if s['N'] in (5293,17947) and s['prior']=='balanced_wheel' and s['method'] in ('prefix','rank_encoded','rank_direct_dc'):
                    limit=row['native_twoq']+max(3,math.ceil(.1*row['native_twoq']))
                    alternatives=[(a,qc) for a,qc in items if a['resource_feasible'] and a['native_twoq']<=limit
                        and a['physical_qubits']!=row['physical_qubits']]
                    if alternatives:
                        a,qc=min(alternatives,key=lambda z:(z[0]['calibration_gate_risk'],z[0]['native_twoq'],z[0]['native_depth']))
                        a=dict(a,name=name+'_risk');pre.append(a);cs.append(qc)
                        for label,circ in [('logical',z),('native',qc)]:
                            with (OUT/f"{a['name']}_{label}.qpy").open('wb') as f:qpy.dump(circ,f)
            else:skipped.append(row)
        d.update(preflight=pre,preflight_audit=audit,skipped=skipped,circuit_sha256={p.name:sha256(p) for p in OUT.glob('*.qpy')});save(d)
        if not cs:
            d['status']='PREFLIGHT_ONLY';save(d);print(json.dumps(d,default=str),flush=True);return 0
        sampler=SamplerV2(mode=b,options={'max_execution_time':CAP,'dynamical_decoupling':{'enable':False},'twirling':{'enable_gates':False,'enable_measure':False}})
        assert assert_open_plan_submission(service,b)['open_plan_verified']
        d['status']='TRAINING_SUBMISSION';save(d)
        job=sampler.run(cs,shots=TRAIN);d['training_job_id']=job.job_id();save(d);print(json.dumps(dict(training_job_id=d['training_job_id'])),flush=True)
        result=job.result(timeout=600);assert len(result)==len(cs)
        training=[assess(pub.data.meas.get_counts(),s,False) for pub,s in zip(result,pre)]
        d['training']=training;save(d)
        groups=defaultdict(list)
        for i,s in enumerate(training):groups[(s['N'],s['prior'],s['readout'])].append(i)
        selected=[];decisions=[]
        for key,idx in groups.items():
            baseline=min(idx,key=lambda i:(training[i]['native_twoq'],training[i]['native_depth']))
            gmin=training[baseline]['native_twoq'];limit=gmin+max(3,math.ceil(.1*gmin))
            frontier=metrics.pareto_front([training[i] for i in idx])
            best=max((r for r in frontier if r['native_twoq']<=limit),key=lambda r:(r['retention_lower_95'],-r['native_twoq']))
            winner=next(i for i in idx if training[i]['name']==best['name'])
            selected.extend([winner,baseline]);decisions.append(dict(group=list(key),gate_minimum=training[baseline]['name'],
                chosen=best['name'],gate_budget=limit,training_retention_lower_95=best['retention_lower_95'],
                frontier=[r['name'] for r in frontier]))
        selected=list(dict.fromkeys(selected));d['selection']=decisions;d['status']='HOLDOUT_PENDING';save(d)
        holdprov=snapshot(b,OUT,'holdout');d['calibration_holdout']=holdprov
        assert assert_open_plan_submission(service,b)['open_plan_verified']
        job=sampler.run([attach(cs[i].copy(),holdprov) for i in selected],shots=HOLD)
        d['holdout_job_id']=job.job_id();save(d);print(json.dumps(dict(holdout_job_id=d['holdout_job_id'])),flush=True)
        result=job.result(timeout=600);assert len(result)==len(selected)
        d['results']=[assess(pub.data.meas.get_counts(),pre[i],True) for pub,i in zip(result,selected)]
        d['status']='MEASURED_REAL_QPU';save(d);print(json.dumps(d,default=str),flush=True);return 0
    except Exception as e:
        import traceback
        traceback.print_exc();d.update(status='STOPPED_NO_RETRY',reason=type(e).__name__+': '+str(e)[:400]);save(d)
        print(json.dumps(d,default=str),flush=True);return 1
if __name__=='__main__':raise SystemExit(main())
