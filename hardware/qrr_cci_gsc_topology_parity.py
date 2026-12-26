"""CCI-T parity walk on calibrated connected Fez patches.
Public arithmetic and device topology only; no factor-informed synthesis.
All parity walks restore the full invertible linear basis before H/readout.
"""
import math,time,random,cmath,json,os,heapq
from pathlib import Path
from collections import Counter,defaultdict,deque
from functools import lru_cache
from datetime import datetime,timezone
from qiskit import QuantumCircuit,ClassicalRegister,qpy
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission
from qrr_hardware_provenance import snapshot,attach,sha256
from qrr_cci_topology_carry_reuse import decode,native_stats
from qrr_cci_gsc_clean_state_fold import compact,sparse,public_modulus_width,topology_layout
import qrr_cci_gsc_boundary_residual as old
rec=old.rec;base=old.base
OUT=Path('results/real_qpu/cci_gsc_topology_parity')
SHOTS=old.SHOTS;CAP=old.CAP;TWO_CAP=old.TWO_CAP;DEPTH_CAP=old.DEPTH_CAP
SPECS=[(1591,6,11,'harmonic5_1'),(1591,6,7,'one_pi'),(1591,6,6,'zero'),
       (1591,6,12,'one_halfpi'),(5293,7,8,'one_pi'),(5293,7,7,'zero'),
       (5293,7,14,'one_halfpi'),(17947,8,8,'zero'),(17947,8,16,'one_halfpi'),
       (143,4,8,'dyadic_echo'),(143,4,8,'one_halfpi'),(209,5,9,'one_halfpi'),
       (1517,6,7,'harmonic5_0'),(1517,6,12,'one_halfpi'),
       (91,4,8,'one_halfpi'),(209,5,5,'zero'),(1517,6,6,'zero')]
def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')

def bits(x):return [i for i in range(x.bit_length()) if (x>>i)&1]

class Patch:
    def __init__(self,n,edges):
        self.n=n;self.g={i:set() for i in range(n)};self.err={}
        for a,b,e in edges:
            self.g[a].add(b);self.g[b].add(a);self.err[tuple(sorted((a,b)))]=float(e)
        self.paths={}
        for i in range(n):
            dist={i:0.};queue=[(0.,i,(i,))]
            while queue:
                d,u,p=heapq.heappop(queue)
                if d!=dist[u]:continue
                self.paths[i,u]=p
                for v in sorted(self.g[u]):
                    a=d+1+4*self.err[tuple(sorted((u,v)))]
                    if a<dist.get(v,math.inf):
                        dist[v]=a;heapq.heappush(queue,(a,v,p+(v,)))
        assert len(self.paths)==n*n,'patch not connected'
    def cost(self,ops):
        return sum(1+4*self.err[tuple(sorted((a,b)))] for a,b in ops)
    def remote(self,a,b):
        p=self.paths[a,b];e=list(zip(p,p[1:]))
        if len(e)==1:return e
        # Dirty-intermediate bridge: exactly one transvection a -> b,
        # without a SWAP and without assuming intermediate wires are zero.
        return e+list(reversed(e[:-1]))+e[1:]+list(reversed(e[1:-1]))
    def parity_tree(self,subset,root):
        terminals=set(bits(subset));assert root in terminals
        tree={root:set()};remaining=terminals-{root}
        while remaining:
            a,b=min(((a,b) for a in remaining for b in tree),key=lambda t:(len(self.paths[t]),t))
            path=self.paths[a,b]
            for u,v in zip(path,path[1:]):
                tree.setdefault(u,set()).add(v);already=v in tree
                tree.setdefault(v,set()).add(u)
                if already:break
            remaining-=set(tree)
        # Make all Steiner vertices active in the coefficient representation.
        # A CX(control,target) toggles the control coefficient if target is active.
        active=set(terminals);ops=[]
        while set(tree)-active:
            u,v=min((u,v) for u in set(tree)-active for v in tree[u] if v in active)
            ops.append((u,v));active.add(u)
        order=[root];parent={root:None}
        for u in order:
            for v in sorted(tree[u]):
                if v not in parent:parent[v]=u;order.append(v)
        assert len(order)==len(tree)
        for u in reversed(order[1:]):ops.append((u,parent[u]))
        return ops

def basis_solver(rows):
    basis={}
    for i,a in enumerate(rows):
        z=1<<i
        while a:
            p=a.bit_length()-1
            if p not in basis:basis[p]=(a,z);break
            b,y=basis[p];a^=b;z^=y
        assert a,'singular parity basis'
    def solve(a):
        z=0
        while a:
            b,y=basis[a.bit_length()-1];a^=b;z^=y
        return z
    return solve

def restore_rows(rows,patch,reverse_ops):
    # Exact GF(2) row elimination with remote dirty-wire bridges.
    a=rows[:];ops=[]
    def cx(u,v):
        a[v]^=a[u];ops.extend(patch.remote(u,v))
    for i in range(patch.n):
        if not ((a[i]>>i)&1):
            j=min((j for j in range(i+1,patch.n) if (a[j]>>i)&1),key=lambda j:len(patch.paths[i,j]))
            cx(i,j);cx(j,i);cx(i,j)
        for j in range(patch.n):
            if j!=i and (a[j]>>i)&1:cx(i,j)
    assert a==[1<<i for i in range(patch.n)]
    def cancel(seq):
        out=[]
        for e in seq:
            if out and out[-1]==e:out.pop()
            else:out.append(e)
        return out
    r=cancel(ops);inv=cancel(list(reversed(reverse_ops)))
    return min((r,inv),key=lambda s:(len(s),patch.cost(s)))

def walk_diagonal(poly,M,patch,seed=0):
    coeff,D=old.parity_coefficients(poly,M);unpaid={a:v for a,v in coeff.items() if a}
    rows=[1<<i for i in range(patch.n)];c=QuantumCircuit(patch.n);history=[]
    c.global_phase=math.tau*coeff.get(0,0)/D
    rng=random.Random(seed)
    def pay():
        for j,a in enumerate(rows):
            if a in unpaid:c.p(math.tau*unpaid.pop(a)/D,j)
    def op(a,b):
        c.cx(a,b);rows[b]^=rows[a];history.append((a,b))
    pay()
    while unpaid:
        solve=basis_solver(rows);cands=[]
        for a in sorted(unpaid):
            support=solve(a);ids=bits(support)
            assert len(ids)>1
            lo=min(sum(len(patch.paths[i,j])-1 for j in ids) for i in ids)
            cands.append((len(ids),lo,rng.random() if seed else 0,a,support))
        # Bound search; rank by topology-aware cost and other parities exposed.
        ranked=[]
        for _,_,_,a,support in sorted(cands)[:12]:
            for root in bits(support):
                seq=patch.parity_tree(support,root)
                tmp=rows[:];hits=set()
                for u,v in seq:
                    tmp[v]^=tmp[u]
                    if tmp[v] in unpaid:hits.add(tmp[v])
                assert tmp[root]==a and a in hits
                rank=(len(seq)/len(hits),patch.cost(seq)/len(hits),len(seq),rng.random() if seed else 0,a,root)
                ranked.append((rank,seq))
        _,seq=min(ranked,key=lambda z:z[0])
        for u,v in seq:op(u,v);pay()
    for u,v in restore_rows(rows,patch,history):c.cx(u,v);rows[v]^=rows[u]
    assert rows==[1<<i for i in range(patch.n)]
    return c

def bridge_diagonal(poly,M,patch,m):
    # Matched fixed-pivot parity network, but bridge all nonlocal CXs
    # through the same connected patch (no compiler-inserted SWAPs).
    # Build on the active logical width, avoiding hidden ancilla allocation.
    logical=max(m,max([0]+[a.bit_length() for a in poly]))
    c0=old.best_parity(poly,M,logical,m)
    c=QuantumCircuit(patch.n);c.global_phase=c0.global_phase
    for inst in c0.data:
        name=inst.operation.name;ix=[c0.find_bit(q).index for q in inst.qubits]
        if name=='cx':
            for a,b in patch.remote(*ix):c.cx(a,b)
        elif name=='p':c.p(float(inst.operation.params[0]),ix[0])
        else:raise ValueError(name)
    return c

def score(c,patch):
    ops=[]
    for inst in c.data:
        if inst.operation.name=='cx':
            ops.append(tuple(c.find_bit(q).index for q in inst.qubits))
    return (len(ops),patch.cost(ops),c.depth(),len(c.data))


def virtual_diagonal(poly,M,patch,m):
    """Topology-scored parity pivots; leave SWAP scheduling to SABRE.
    All output wires can be pivots, not only the highest logical index.
    """
    logical=max(m,max([0]+[a.bit_length() for a in poly]));n=patch.n
    # Favor pivot orders where the central vertices are last. Include fixed
    # seeded permutations, avoiding data-dependent circuit selection.
    coord=list(range(logical));rng=random.Random(511)
    central=sorted(coord,key=lambda i:-sum(len(patch.paths[i,j]) for j in coord))
    orders=[coord,list(reversed(coord)),central,list(reversed(central)),
            list(range(m,logical))+list(range(m))]
    for _ in range(10):
        order=coord[:];rng.shuffle(order);orders.append(order)
    cs=[]
    for order in dict.fromkeys(tuple(o) for o in orders):
        q=old.parity_circuit(poly,M,logical,list(order))
        c=QuantumCircuit(n);c.compose(q,qubits=range(logical),inplace=True)
        cs.append(c)
    return min(cs,key=lambda c:virtual_score(c,patch))

def virtual_score(c,patch):
    weighted=0.;count=0
    for inst in c.data:
        if inst.operation.name=='cx':
            a,b=[c.find_bit(q).index for q in inst.qubits];path=patch.paths[a,b]
            count+=1;weighted+=1+1.6*(len(path)-2)+4*sum(patch.err[tuple(sorted((u,v)))] for u,v in zip(path,path[1:]))
    return (weighted,count,c.depth(),len(c.data))

def arm_score(c,patch,arm):
    return virtual_score(c,patch) if arm=='virtual' else score(c,patch)

def routed_diag(poly,M,patch,m,arm):
    if arm=='virtual':return virtual_diagonal(poly,M,patch,m)
    if arm=='bridge':return bridge_diagonal(poly,M,patch,m)
    candidates=[walk_diagonal(poly,M,patch,seed) for seed in (0,113)]
    return min(candidates,key=lambda c:score(c,patch))

@lru_cache(None)
def phase_options(N,w,K,t):
    m=w-2;M=1<<(K-w);rank=[]
    for flip in rec.polarities(m):
        poly=old.residual_poly(N,w,K,t,flip)
        c=old.best_parity(poly,M,m,m)
        rank.append((c.count_ops().get('cx',0),c.depth(),flip,poly))
    out=sorted(rank,key=lambda a:a[:3])[:3]
    if not any(a[2]==0 for a in out):out.append(next(a for a in rank if a[2]==0))
    return out

@lru_cache(None)
def material_options(N,w):
    m=w-2;n=2*w-3;rank=[]
    for flip in rec.polarities(m):
        for tree_on in (False,True):
            ds,tree=rec.xor_tree(rec.bounded_anf(N,w,flip)[1:],tree_on)
            poly={a|(1<<(m+j)):1 for j,d in enumerate(ds) for a in d}
            active=tuple(m+j for j,d in enumerate(ds) if d)
            logical=old.best_parity(poly,2,n,m)
            rank.append((logical.count_ops().get('cx',0)+len(tree),logical.depth(),flip,tree_on,poly,active,tree))
    rank.sort(key=lambda a:a[:4])
    # Keep resource-selected alternatives; no arithmetic truth-table search.
    out=rank[:4]
    for v in (False,True):
        a=next(a for a in rank if a[2]==0 and a[3]==v)
        if a not in out:out.append(a)
    return out

def routed_phase(N,w,K,t,patch,arm):
    m=w-2;M=1<<(K-w);cs=[]
    for _,_,flip,poly in phase_options(N,w,K,t):
        c=QuantumCircuit(patch.n)
        if flip:c.x(bits(flip))
        c.compose(routed_diag(poly,M,patch,m,arm),inplace=True)
        if flip:c.x(bits(flip))
        cs.append(c)
    return min(cs,key=lambda c:arm_score(c,patch,arm))

def routed_material(N,w,patch,arm):
    m=w-2;cs=[]
    for _,_,flip,_,poly,active,tree in material_options(N,w):
        c=QuantumCircuit(patch.n)
        if flip:c.x(bits(flip))
        if active:c.h(list(active))
        c.compose(routed_diag(poly,2,patch,m,arm),inplace=True)
        if active:c.h(list(active))
        if flip:c.x(bits(flip))
        for p,j in tree:
            for a,b in ([(m+p,m+j)] if arm=='virtual' else patch.remote(m+p,m+j)):c.cx(a,b)
        cs.append(c)
    return min(cs,key=lambda c:arm_score(c,patch,arm))

def routed_reflection(m,beta,patch,arm):
    c=QuantumCircuit(patch.n);c.x(range(m));v=round(4*beta/math.tau)
    assert abs(v*math.tau/4-beta)<1e-12
    c.compose(routed_diag({(1<<m)-1:v},4,patch,m,arm),inplace=True)
    c.x(range(m));return c

def make(N,w,K,mode,patch,arm):
    m=w-2;c=QuantumCircuit(patch.n);c.h(range(m))
    for t,beta in base.SCHEDULES[mode]:
        c.compose(routed_phase(N,w,K,t,patch,arm),inplace=True)
        c.h(range(m));c.compose(routed_reflection(m,beta,patch,arm),inplace=True);c.h(range(m))
    c.compose(routed_material(N,w,patch,arm),inplace=True);return c

def reference(N,w,K,mode):
    labels=base.labels_for(N,w,True);a={x:1/math.sqrt(len(labels))+0j for x in labels}
    for t,beta in base.SCHEDULES[mode]:
        a={x:z*cmath.exp(1j*math.tau*((t*labels[x])%(1<<K))/(1<<K)) for x,z in a.items()}
        mean=sum(a.values())/len(a);a={x:z+(cmath.exp(1j*beta)-1)*mean for x,z in a.items()}
    return labels,a

def verify(c,N,w,K,mode,arm):
    n=2*w-3;labels,a=reference(N,w,K,mode);v=sparse(c)
    err=max(abs(v.get(x,0)-a.get(x,0)) for x in set(v)|set(a))
    assert err<1e-8 and all(x<1<<n for x in v),(N,K,mode,arm,err)
    p=sum(abs(v.get(x,0))**2 for x,r in labels.items() if r==0);modp=sum(abs(v.get(x,0))**2 for x,r in labels.items() if r%(1<<K)==0)
    return dict(N=N,width=w,arm=arm,mode=mode,modulus_width=K,prefix_bits=K-w,
        phase_profile='bilinear',ideal_success=p,ideal_modular_success=modp,
        ideal_modular_false_positive_probability=max(0,modp-p),
        baseline_factor_probability=sum(r==0 for r in labels.values())/len(labels),
        data_qubits=n,workspace_qubits=c.num_qubits-n,logical_ops=dict(c.count_ops()),logical_depth=c.depth(),amplitude_validation_max_error=err)

def dirty_validation():
    count=0
    for n in (3,4,6,8):
        for shape in ('path','branch'):
            P=Patch(n,[(i-1 if shape=='path' else (i-1)//2,i,0.) for i in range(1,n)])
            rng=random.Random(42+n);poly={rng.randrange(1<<n):rng.randrange(16) for _ in range(12)}
            for arm in ('walk','bridge','virtual'):
                c=routed_diag(poly,16,P,n,arm)
                for x in range(1<<n):
                    want=cmath.exp(1j*math.tau*sum(v for a,v in poly.items() if x&a==a)/16)
                    z=sparse(c,x);assert set(z)=={x} and abs(z[x]-want)<1e-8,(n,shape,arm,x)
                    count+=1
    return count

def abstract_validation():
    # Independent exact state checks on path and branched degree-three graphs.
    out=[]
    for N,w,K,mode in SPECS:
        n=2*w-3
        for shape in ('path','branched'):
            edges=[(i-1 if shape=='path' else (i-1)//2,i,0.) for i in range(1,n)]
            patch=Patch(n,edges)
            for arm in ('walk','bridge','virtual'):
                c=make(N,w,K,mode,patch,arm);out.append(dict(verify(c,N,w,K,mode,arm),shape=shape))
    return out

def backend_graph(b):
    props=b.properties();quality={}
    for i in range(b.num_qubits):
        try:
            if props.is_qubit_operational(i):
                q=float(props.readout_error(i))+3e-6/float(props.t2(i))
                if math.isfinite(q):quality[i]=q
        except Exception:pass
    g={i:set() for i in quality};errors={}
    for a,z in b.coupling_map.get_edges():
        if a not in g or z not in g:continue
        e=[]
        for name in ('cz','ecr','cx'):
            for pair in ((a,z),(z,a)):
                try:
                    x=b.target[name][pair].error
                    if x is not None and math.isfinite(x) and x<1:e.append(float(x))
                except Exception:pass
        if not e:continue
        g[a].add(z);g[z].add(a);errors[tuple(sorted((a,z)))]=min(e)
    if not errors:raise RuntimeError('No calibrated two-qubit coupling edges')
    return g,quality,errors

def patch_from(layout,g,errors):
    return Patch(len(layout),[(i,j,errors[tuple(sorted((a,z)))]) for i,a in enumerate(layout)
                  for j,z in enumerate(layout) if i<j and z in g[a]])

def layouts(b,c,n,g,quality,errors):
    # Connected patches grown from strong calibration seeds; assignment
    # chooses weighted interaction distances, never factor outcomes.
    rng=random.Random(5901);inter=Counter()
    for inst in c.data:
        if len(inst.qubits)==2:
            a,z=sorted(c.find_bit(q).index for q in inst.qubits);inter[a,z]+=1
    candidates=[]
    try:
        hint=topology_layout(b,c,n)
        if hint is not None and len(hint)==n:candidates.append(tuple(hint))
    except Exception:pass
    starts=sorted(g,key=lambda a:(quality[a]+min([errors[tuple(sorted((a,z)))] for z in g[a]] or [1.]),a))[:14]
    for start in starts:
        patch=[start]
        while len(patch)<n:
            front=set().union(*(g[a] for a in patch))-set(patch)
            if not front:break
            a=min(front,key=lambda a:(quality[a]+min(errors[tuple(sorted((a,z)))] for z in g[a] if z in patch)-.008*len(g[a]&set(patch)),a))
            patch.append(a)
        if len(patch)!=n:continue
        try:P=patch_from(patch,g,errors)
        except AssertionError:continue
        # Precompute weighted distance for the fixed patch and optimize logical assignment.
        dist={(a,z):len(P.paths[i,j])-1 for i,a in enumerate(patch) for j,z in enumerate(patch)}
        def loss(l):
            return sum(v*dist[l[i],l[j]] for (i,j),v in inter.items())+.2*sum(quality[x] for x in l)
        cur=patch[:];value=loss(cur);best=(value,cur[:])
        for k in range(240):
            i,j=rng.sample(range(n),2);trial=cur[:];trial[i],trial[j]=trial[j],trial[i];v=loss(trial)
            if v<=value or rng.random()<math.exp(min(0,(value-v)/max(.1,5*(1-k/240)))):
                cur=trial;value=v
            if v<best[0]:best=(v,trial[:])
        candidates.append(tuple(best[1]))
    uniq=[]
    for l in dict.fromkeys(candidates):
        try:P=patch_from(l,g,errors)
        except Exception:continue
        dist=sum(v*(len(P.paths[i,j])-1) for (i,j),v in inter.items())
        risk=sum(quality[x] for x in l)+sum(P.err.values())
        uniq.append((dist,risk,l))
    # Keep best three geometries, with different patch sets where possible.
    out=[];sets=set()
    for _,_,l in sorted(uniq):
        if frozenset(l) in sets:continue
        out.append(l);sets.add(frozenset(l))
        if len(out)==3:break
    return out

def main():
    d=dict(experiment='CCI_GSC_topology_parity',research_lead='Chase Lunsford / CaMaLabs',
        utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
        status='PREFLIGHT_PENDING',paid_runtime_authorized=False,simulator_fallback=False,no_postselection=True,
        max_jobs=1,max_execution_time_seconds_per_job=CAP,shots_per_circuit=SHOTS,native_twoq_cap=TWO_CAP,
        previous_receipt='results/real_qpu/cci_gsc_boundary_residual/receipt_52016227185.json',
        comparison='Same public bilinear phase schedule, calibrated connected patches, parity-basis walks, exact dirty bridges, and topology-scored logical parity pivots versus ordinary parity synthesis. Selection by native gates and depth, not recovery.')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return 1
    try:
        d['dirty_basis_columns_verified']=dirty_validation();d['abstract_validation']=abstract_validation();save(d)
        print(json.dumps(dict(abstract_validation='PASS',count=len(d['abstract_validation']))),flush=True)
        token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
        if not token:raise RuntimeError('Missing IBM credential')
        opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
        if os.getenv('IBM_QUANTUM_INSTANCE','').strip():opts['instance']=os.getenv('IBM_QUANTUM_INSTANCE').strip()
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service)
        b=service.backend('ibm_fez')
        if b.configuration().simulator is not False or not b.status().operational:raise RuntimeError('Fez unavailable')
        assert_open_plan_submission(service,b);prov=snapshot(b,OUT,'benchmark');d['calibration']=prov
        g,quality,errors=backend_graph(b);pre=[];cs=[];skipped=[];audit=[];ideal=[]
        for N,w,K,mode in SPECS:
            n=2*w-3
            baseline=old.make(N,w,K,mode,'parity_all')
            patches=layouts(b,baseline,n,g,quality,errors)
            print(json.dumps(dict(N=N,K=K,mode=mode,patch_count=len(patches))),flush=True)
            builds=[('baseline',baseline,None,'parity_all')]
            alternate=old.make(N,w,K,mode,'parity_phase')
            builds.append(('baseline',alternate,None,'parity_phase'))
            # Baseline receives the same patch/seed search as the routed arms.
            builds.extend(('baseline',baseline,l,'parity_all') for l in patches)
            if alternate.num_qubits==n:builds.extend(('baseline',alternate,l,'parity_phase') for l in patches)
            for l in patches:
                P=patch_from(l,g,errors)
                for arm in ('walk','bridge','virtual'):
                    c=make(N,w,K,mode,P,arm);builds.append((arm,c,l,arm))
            candidates=defaultdict(list)
            for arm,c,layout,variant in builds:
                stat=verify(c,N,w,K,mode,arm)
                stat.update(layout=list(layout) if layout is not None else None,synthesis_variant=variant)
                ideal.append(stat)
                name=f'N{N}_{arm}_K{K}_{mode}'
                z=c.copy();cr=ClassicalRegister(n,'meas');z.add_register(cr);z.measure(range(n),cr)
                for seed in ((2075,117,89) if arm=='baseline' and layout is None else (2075,117) if arm in ('baseline','virtual') else (2075,)):
                    try:
                        t=time.perf_counter()
                        pm=generate_preset_pass_manager(backend=b,optimization_level=3,seed_transpiler=seed,
                          initial_layout=list(layout) if layout is not None else None,routing_method='none' if arm in ('walk','bridge') else 'sabre')
                        isa=attach(pm.run(z),prov);two,depth,used=native_stats(isa)
                        row=dict(stat,name=name,seed=seed,native_twoq=two,native_depth=depth,physical_qubits=used,
                                 transpile_seconds=time.perf_counter()-t)
                        try:row['estimated_duration_seconds']=float(isa.estimate_duration(b.target,unit='s'))
                        except Exception:row['estimated_duration_seconds']=None
                        audit.append(row);candidates[arm].append((row,z,isa))
                    except Exception as e:audit.append(dict(stat,name=name,seed=seed,reason=type(e).__name__+': '+str(e)[:200]))
            for arm,items in candidates.items():
                row,z,isa=min(items,key=lambda a:(a[0]['native_twoq'],a[0]['native_depth'],a[0]['estimated_duration_seconds'] or math.inf))
                for label,qc in [('logical',z),('native',isa)]:
                    with (OUT/f"{row['name']}_{label}.qpy").open('wb') as f:qpy.dump(qc,f)
                if row['native_twoq']>TWO_CAP or row['native_depth']>DEPTH_CAP:
                    skipped.append(dict(row,reason='Common native resource cap'));continue
                pre.append(row);cs.append(isa)
            d.update(ideal=ideal,preflight_audit=audit,feasible_candidates=pre,skipped=skipped);save(d)
        selected=[]
        # Matched baseline plus best topology arm in fixed priority order.
        for N,w,K,mode in SPECS:
            group=[i for i,r in enumerate(pre) if r['N']==N and r['modulus_width']==K and r['mode']==mode]
            for arms in (('walk','bridge','virtual'),('baseline',)):
                idx=[i for i in group if pre[i]['arm'] in arms]
                if idx:selected.append(min(idx,key=lambda i:(pre[i]['native_twoq'],pre[i]['native_depth'])))
        selected=list(dict.fromkeys(selected+list(range(len(pre)))))[:32]
        d['resource_feasible_not_submitted']=[r for i,r in enumerate(pre) if i not in selected]
        pre=[pre[i] for i in selected];cs=[cs[i] for i in selected];d['preflight']=pre
        d['circuit_sha256']={p.name:sha256(p) for p in OUT.glob('*.qpy')};save(d)
        if not cs:
            d['status']='PREFLIGHT_ONLY_NO_FEASIBLE_HARDWARE';save(d);print(json.dumps(d,default=str),flush=True);return 0
        sampler=SamplerV2(mode=b,options={'max_execution_time':CAP,'dynamical_decoupling':{'enable':False},'twirling':{'enable_gates':False,'enable_measure':False}})
        assert assert_open_plan_submission(service,b)['open_plan_verified']
        d['status']='SUBMISSION_ATTEMPT';save(d)
        job=sampler.run(cs,shots=SHOTS);d['job_id']=job.job_id();save(d)
        print(json.dumps(dict(job_id=job.job_id())),flush=True)
        result=job.result(timeout=600);assert len(result)==len(cs);out=[]
        for pub,s in zip(result,pre):
            counts=pub.data.meas.get_counts();total=sum(counts.values())
            hits=sum(v for bit,v in counts.items() if math.prod(decode(int(bit,2),s['width']))==s['N'])
            mod_hits=sum(v for bit,v in counts.items() if (math.prod(decode(int(bit,2),s['width']))-s['N'])%(1<<s['modulus_width'])==0)
            p=hits/total;dur=s['estimated_duration_seconds']
            out.append(dict(s,counts=counts,shots=total,correct_pair_count=hits,unconditional_success=p,
                modular_success=mod_hits/total,modular_false_positive_probability=(mod_hits-hits)/total,
                expected_shots_to_success=1/p if p else None,expected_native_twoq_per_success=s['native_twoq']/p if p else None,
                estimated_duration_per_success_seconds=dur/p if p and dur is not None else None))
        d['results']=out;d['status']='MEASURED_REAL_QPU';save(d);print(json.dumps(d,default=str),flush=True);return 0
    except Exception as e:
        d.update(status='STOPPED_NO_RETRY',reason=type(e).__name__+': '+str(e)[:400]);save(d)
        print(json.dumps(d,default=str),flush=True);return 1
if __name__=='__main__':raise SystemExit(main())
