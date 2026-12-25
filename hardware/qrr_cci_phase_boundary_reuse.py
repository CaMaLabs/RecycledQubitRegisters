"""CCI phase-exact coherent carry boundary synthesis.
"""
import os,json
from collections import Counter
import math,random
from pathlib import Path
from datetime import datetime,timezone
from qiskit import QuantumCircuit,QuantumRegister,ClassicalRegister,qpy
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService,SamplerV2
from ibm_runtime_guard import assert_open_plan_submission
from qrr_hardware_provenance import snapshot,attach,sha256
OUT=Path('results/real_qpu/cci_phase_boundary_reuse')
SHOTS=192;CAP=30

def save(d):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(d,default=str,indent=2)+'\n')
def block(d,reason):
    d.update(status='PREFLIGHT_BLOCKED',reason=reason);save(d);print(json.dumps(d,default=str),flush=True);return 1




from qiskit.quantum_info import Statevector
from qrr_cci_stateprep_global_witness import mul,product
PRIOR=Path('results/real_qpu/cci_topology_carry_reuse/receipt_51750838868.json')
CASES=[(209,5),(1517,6),(1591,6)]
PREP_CAP=36
EXTENDED_PREP_CAP=60
ZERO=2*math.pi

def polys(N,w):
    m=w-2
    p=[{0}]+[{1<<i} for i in range(m)]+[{0}]
    q=[{0}]+[set() for _ in range(w-1)]
    for k in range(1,w):q[k]=product(p,q)[k]^({0} if (N>>k)&1 else set())
    return q[1:]
def prep(N,w):
    m=w-2;n=2*w-3;c=QuantumCircuit(n,name=f'CCI_intact_{N}')
    c.h(range(m))
    for k,terms in enumerate(polys(N,w),m):
        for mask in sorted(terms):
            controls=[i for i in range(m) if mask>>i&1]
            if not controls:c.x(k)
            elif len(controls)==1:c.cx(controls[0],k)
            elif len(controls)==2:c.ccx(*controls,k)
            else:c.mcx(controls,k)
    return c
def decode(i,w):
    m=w-2
    return (1<<(w-1))+1+2*(i&((1<<m)-1)),1+2*(i>>m)
def ideal(N,w):
    c=prep(N,w);v=Statevector.from_instruction(c)
    valid=factor=0.
    for i,p in enumerate(v.probabilities()):
        a,b=decode(i,w);valid+=p*(a*b%(1<<w)==N%(1<<w));factor+=p*(a*b==N)
    assert abs(valid-1)<1e-10
    assert abs(Statevector.from_instruction(c.compose(c.inverse())).probabilities()[0]-1)<1e-10
    # All candidate amplitudes equal, no secret factors in the prep.
    assert sum(v.probabilities()>1e-10)==1<<(w-2)
    return dict(mod_valid=valid,factor_success=factor,logical_ops=dict(c.count_ops()),data_qubits=c.num_qubits,
                logical_depth=c.depth(),polys=[sorted(x) for x in polys(N,w)])

import itertools,heapq
from functools import lru_cache
def truth(poly,m):
    return sum((sum((x & a)==a for a in poly)%2)<<x for x in range(1<<m))
def synth(target,controls,m,max_degree=3,costs=(3,10,60,140),penalty=None):
    full=(1<<(1<<m))-1
    options={full:(costs[0],(),())}
    for k in range(1,min(max_degree,len(controls))+1):
        for ix in itertools.combinations(range(len(controls)),k):
            for neg in itertools.product((False,True),repeat=k):
                v=full
                for i,n in zip(ix,neg):v&=(controls[i]^full) if n else controls[i]
                if not v:continue
                cost=costs[k]+2*sum(neg)+(penalty(ix) if penalty is not None else 0)
                cand=(cost,ix,neg)
                if v not in options or cand<options[v]:options[v]=cand
    dist={0:0};paths={};heap=[(0,0)]
    while heap:
        cost,x=heapq.heappop(heap)
        if cost!=dist[x]:continue
        if x==target:break
        for mask,op in options.items():
            y=x^mask;nc=cost+op[0]
            if nc<dist.get(y,10**9):
                dist[y]=nc;paths[y]=(x,op);heapq.heappush(heap,(nc,y))
    if target not in dist:raise RuntimeError('no synthesis')
    out=[];x=target
    while x:
        x,op=paths[x];out.append(op)
    return dist[target],out[::-1]
def plans(polys,m,costs=(3,10,60,140)):
    ctr=[truth({1<<i},m) for i in range(m)]
    out=[]
    for p in polys:
        t=truth(p,m);out.append(synth(t,ctr,m,costs=costs));ctr.append(t)
    return out

@lru_cache(maxsize=None)
def plan(N,w,variant):
    costs={'native':(3,10,60,140),'balanced':(3,14,60,180),'nonlinear':(3,8,80,240)}[variant]
    return plans(polys(N,w),w-2,costs=costs)

def rcr_quotient(N,w,variant):
    m=w-2;c=QuantumCircuit(2*w-3,name=f'RCR_{N}_{variant}')
    for k,(_,ops) in enumerate(plan(N,w,variant),m):
        for _,ix,neg in ops:
            for i,b in zip(ix,neg):
                if b:c.x(i)
            if not ix:c.x(k)
            elif len(ix)==1:c.cx(ix[0],k)
            elif len(ix)==2:c.ccx(*ix,k)
            else:c.mcx(list(ix),k)
            for i,b in zip(ix,neg):
                if b:c.x(i)
    return c

def rcr_prep(N,w,variant):
    c=QuantumCircuit(2*w-3);c.h(range(w-2));c.compose(rcr_quotient(N,w,variant),inplace=True);return c

def verify_case(N,w):
    base=ideal(N,w);ref=Statevector.from_instruction(prep(N,w))
    out={'baseline':base,'variants':{}}
    m=w-2
    for variant in ('native','balanced','nonlinear'):
        q=rcr_quotient(N,w,variant);c=rcr_prep(N,w,variant)
        v=Statevector.from_instruction(c)
        overlap=abs(ref.inner(v))**2
        assert abs(overlap-1)<1e-10,(N,variant,overlap)
        # Verify every input column of the clean-quotient subspace;
        # no hidden relative phases, measurements or discarded scratch.
        for x in range(1<<m):
            u=QuantumCircuit(2*w-3)
            for i in range(m):
                if x>>i&1:u.x(i)
            u.compose(q,inplace=True)
            target=(N*pow((1<<(w-1))+1+2*x,-1,1<<w)%(1<<w))>>1
            expected=x+(target<<m)
            sv=Statevector.from_instruction(u)
            assert abs(sv.data[expected]-1)<1e-10,(N,variant,x,sv.data[expected])
        assert abs(Statevector.from_instruction(c.compose(c.inverse())).probabilities()[0]-1)<1e-10
        out['variants'][variant]=dict(overlap=overlap,operations=dict(c.count_ops()),depth=c.depth(),plan=plan(N,w,variant))
    return out


def topology_plan(N,w,layout,dist,weight):
    m=w-2;ctr=[truth({1<<i},m) for i in range(m)];out=[]
    for k,p in enumerate(polys(N,w),m):
        t=truth(p,m)
        def penalty(ix):
            nodes=list(ix)+[k]
            return weight*sum(max(0,dist[layout[a]][layout[b]]-1) for a,b in itertools.combinations(nodes,2))
        out.append(synth(t,ctr,m,costs=(3,10,60,180),penalty=penalty))
        ctr.append(t)
    return out

def circuit_from_plan(N,w,expr):
    c=QuantumCircuit(2*w-3,name=f'topology_aware_{N}');m=w-2
    for k,(_,ops) in enumerate(expr,m):
        for _,ix,neg in ops:
            for i,b in zip(ix,neg):
                if b:c.x(i)
            if not ix:c.x(k)
            elif len(ix)==1:c.cx(ix[0],k)
            elif len(ix)==2:c.ccx(*ix,k)
            else:c.mcx(list(ix),k)
            for i,b in zip(ix,neg):
                if b:c.x(i)
    return c

def verify_topology(N,w,expr):
    q=circuit_from_plan(N,w,expr);m=w-2
    for x in range(1<<m):
        u=QuantumCircuit(2*w-3)
        for i in range(m):
            if x>>i&1:u.x(i)
        u.compose(q,inplace=True)
        target=(N*pow((1<<(w-1))+1+2*x,-1,1<<w)%(1<<w))>>1
        expected=x+(target<<m)
        assert abs(Statevector.from_instruction(u).data[expected]-1)<1e-10
    c=QuantumCircuit(2*w-3);c.h(range(m));c.compose(q,inplace=True)
    overlap=abs(Statevector.from_instruction(prep(N,w)).inner(Statevector.from_instruction(c)))**2
    assert abs(overlap-1)<1e-10
    return c,overlap

def graph_dist(g,good):
    d={}
    for src in good:
        r={i:1000 for i in g};r[src]=0;queue=[src]
        for a in queue:
            for b in g[a]&good:
                if r[b]>r[a]+1:r[b]=r[a]+1;queue.append(b)
        d[src]=r
    return d

def layout_search(N,w,starts,g,dist,quality):
    # Physical distance objective on actual interaction graph of recursive gates.
    # Annealing is only a layout heuristic; compile native gates before ranking.
    c=rcr_prep(N,w,'native');edges=[]
    for inst in c.data:
        inds=[c.find_bit(q).index for q in inst.qubits]
        if len(inds)>1:edges.extend(itertools.combinations(inds,2))
    def cost(p):
        return sum(dist[p[a]][p[b]] for a,b in edges)+.3*sum(quality(i) for i in p)
    rng=random.Random(3941+N);rank={}
    for start in starts:
        if not start or any(i not in dist for i in start):continue
        p=start.copy();score=cost(p)
        for step in range(1200):
            q=p.copy();a=rng.randrange(len(q))
            if rng.random()<.6:
                b=rng.randrange(len(q));q[a],q[b]=q[b],q[a]
            else:
                near=sorted(set().union(*(g[i] for i in q))-set(q))
                near=[i for i in near if i in dist]
                if not near:continue
                q[a]=rng.choice(near)
            v=cost(q);temp=max(.1,4*(1-step/1200))
            if v<=score or rng.random()<math.exp((score-v)/temp):p,score=q,v
            if step%20==0:rank[tuple(p)]=score
        rank[tuple(p)]=score
        rank[tuple(start)]=cost(start)
    return [list(p) for p in sorted(rank,key=lambda p:(rank[p],p))[:5]]


from qiskit.circuit.library import RCCXGate
from qiskit.quantum_info import Operator
def add4(a,b):return tuple((x+y)%4 for x,y in zip(a,b))
def sub4(a,b):return tuple((x-y)%4 for x,y in zip(a,b))
def phase_solver(states,n):
    # Solve relative phase modulo 2pi in quarter turns.  A constant is
    # an irrelevant global phase, removed from each column.
    cols=[tuple((((x>>i)&1)-((states[0]>>i)&1))%4 for x in states) for i in range(n)]
    z=(0,)*len(states);mid=n//2
    def entries(which):
        for coeff in itertools.product(range(4),repeat=len(which)):
            v=z
            for a,i in zip(coeff,which):
                if a:v=add4(v,tuple(a*x%4 for x in cols[i]))
            yield v,coeff,sum(a!=0 for a in coeff)
    left={}
    for v,cf,cost in entries(list(range(mid))):
        if v not in left or cost<left[v][1]:left[v]=(cf,cost)
    right=list(entries(list(range(mid,n))))
    def solve(target):
        best=None
        for v,cf,cost in right:
            need=sub4(target,v)
            if need in left:
                lc,k=left[need];cand=(k+cost,lc+cf)
                if best is None or cand<best:best=cand
        return None if best is None else best[1]
    return solve

def phase_blocks(N,w,variant,boundary):
    m=w-2;n=2*w-3;states=list(range(1<<m))
    expr=plan(N,w,variant);matrix=Operator(RCCXGate()).data
    blocks=[];current=[];phases=[]
    def emit_gate(name,ix):
        nonlocal states
        ix=list(ix);pv=None
        if name=='ccx':
            pv=[]
            for s in states:
                v=sum(((s>>i)&1)<<j for j,i in enumerate(ix))
                u=v^(4 if v&3==3 else 0)
                z=matrix[u,v];assert abs(abs(z)-1)<1e-10
                pv.append(round(math.atan2(z.imag,z.real)/(math.pi/2))%4)
            pv=tuple(pv)
        current.append((name,ix,len(phases) if pv is not None else None))
        if pv is not None:phases.append(pv)
        target=ix[-1];ctrl=ix[:-1]
        states=[s^(1<<target) if all(s>>i&1 for i in ctrl) else s for s in states]
    def finish():
        nonlocal current,phases
        if current:blocks.append((current,phases,states.copy()))
        current=[];phases=[]
    for k,(_,ops) in enumerate(expr,m):
        for _,ix,neg in ops:
            for i,b in zip(ix,neg):
                if b:emit_gate('x',[i])
            emit_gate(('x','cx','ccx','mcx')[len(ix)],list(ix)+[k])
            for i,b in zip(ix,neg):
                if b:emit_gate('x',[i])
        if boundary=='selective':finish()
    finish()
    c=QuantumCircuit(n);info=[]
    for gates,pv,st in blocks:
        solve=phase_solver(st,n);best=(0,0,0,None,0)
        for mask in range(1<<len(pv)):
            phase=(0,)*len(st)
            for j,p in enumerate(pv):
                if mask>>j&1:phase=add4(phase,p)
            target=tuple((phase[0]-x)%4 for x in phase)
            coeff=solve(target)
            if coeff is None:continue
            nz=sum(x!=0 for x in coeff)
            # Single-qubit phase corrections are virtual Rz equivalents.
            cand=(mask.bit_count(),-nz,-mask,coeff,phase[0])
            if cand[:3]>best[:3] or best[3] is None:best=cand
        count,_,negmask,coeff,phase0=best;mask=-negmask
        assert coeff is not None
        for name,ix,j in gates:
            if name=='ccx' and mask>>j&1:c.append(RCCXGate(),ix)
            elif name=='mcx':c.mcx(ix[:-1],ix[-1])
            else:getattr(c,name)(*ix)
        for i,a in enumerate(coeff):
            if a:c.p(a*math.pi/2,i)
        # Include the global correction: basis columns equal exactly,
        # not just up to unrelated candidate-dependent phases.
        origin=sum(a*((st[0]>>i)&1) for i,a in enumerate(coeff))
        c.global_phase-=((phase0+origin)%4)*math.pi/2
        info.append(dict(relative_toffoli=count,total_toffoli=len(pv),correction=list(coeff)))
    return c,info

def phase_candidate(N,w,variant,boundary):
    q,info=phase_blocks(N,w,variant,boundary);m=w-2
    for x in range(1<<m):
        u=QuantumCircuit(2*w-3)
        for i in range(m):
            if x>>i&1:u.x(i)
        u.compose(q,inplace=True)
        target=(N*pow((1<<(w-1))+1+2*x,-1,1<<w)%(1<<w))>>1
        expected=x+(target<<m)
        assert abs(Statevector.from_instruction(u).data[expected]-1)<1e-10,(N,variant,boundary,x)
    c=QuantumCircuit(2*w-3);c.h(range(m));c.compose(q,inplace=True)
    overlap=abs(Statevector.from_instruction(prep(N,w)).inner(Statevector.from_instruction(c)))**2
    assert abs(overlap-1)<1e-10
    return c,info

def native_stats(c):
    two=sum(len(i.qubits)==2 and i.operation.name!='barrier' for i in c.data)
    used=sorted({c.find_bit(q).index for i in c.data if i.operation.name!='barrier' for q in i.qubits})
    return two,c.depth(),used

def get_layout(c):
    a=list(c.layout.initial_index_layout(filter_ancillas=True))
    z=list(c.layout.final_index_layout(filter_ancillas=True))
    assert len(a)==len(z)
    return a,z

def placements(b):
    rows={};circs={}
    g={i:set() for i in range(b.num_qubits)}
    for i,j in b.coupling_map.get_edges():g[i].add(j);g[j].add(i)
    props=b.properties(refresh=True)
    prior=json.loads(PRIOR.read_text())['placements']
    cache={}
    def quality(i):
        if i not in cache:
            try:
                if not props.is_qubit_operational(i):raise ValueError('disabled')
                x=float(props.readout_error(i))+10e-6/float(props.t2(i))
                if not math.isfinite(x):raise ValueError('invalid calibration')
                cache[i]=x
            except Exception as e:
                if not isinstance(e,(ValueError,TypeError,KeyError,ZeroDivisionError,AttributeError)) and type(e).__name__!='BackendPropertyError':raise
                cache[i]=None
        return cache[i]
    good={i for i in g if quality(i) is not None}
    dist=graph_dist(g,good)
    for N,w in CASES:
        a=prep(N,w);n=a.num_qubits
        old_anf=prior.get(f'{N}_anf',{});old_rec=prior.get(f'{N}_recursive',{})
        prev=old_rec.get('initial')
        specs=[('anf',3,seed,None,'baseline',a,None) for seed in (2075,2076)]
        if old_anf.get('initial'):specs.append(('anf',3,2075,old_anf['initial'],'baseline',a,None))
        # Keep the existing best synthesis as a direct control.
        for variant in ('native','balanced','nonlinear'):
            logical=rcr_prep(N,w,variant)
            specs.append(('recursive',3,2075,None,variant,logical,None))
            if prev:specs.append(('recursive',3,2075,prev,variant,logical,None))
        for boundary in ('selective','terminal'):
            logical,info=phase_candidate(N,w,'native',boundary)
            for seed in (2075,2076,2077):
                specs.append(('phase_boundary',3,seed,None,boundary,logical,info))
            if prev:specs.append(('phase_boundary',3,2075,prev,boundary,logical,info))
        candidates=[]
        for mode,level,seed,layout,variant,logical,expr in specs:
            try:
                pm=generate_preset_pass_manager(backend=b,optimization_level=level,initial_layout=layout,seed_transpiler=seed)
                c=pm.run(logical);two,depth,used=native_stats(c);ini,fin=get_layout(c)
                assert len(ini)==n and len(fin)==n
                active=set(used)|set(ini)|set(fin)
                ws=set().union(*(g[i] for i in fin))-active
                ws=[i for i in ws if quality(i) is not None]
                witness=min(ws,key=lambda i:(quality(i),i)) if ws else None
                aux=sorted(active-set(ini))
                row=dict(N=N,width=w,mode=mode,variant=variant,plan=expr,logical_ops=dict(logical.count_ops()),seed=seed,level=level,initial=ini,final=fin,witness=witness,
                         prep_twoq=two,prep_depth=depth,used=sorted(active),return_aux=aux,
                         within_prior_cap=two<=PREP_CAP and depth<=150,
                         feasible=two<=EXTENDED_PREP_CAP and depth<=240 and witness is not None and all(quality(i) is not None for i in active))
                candidates.append((row,c))
            except Exception as e:
                rows[f'{N}_{mode}_{variant}_{seed}_compile_error']=dict(N=N,width=w,mode=mode,seed=seed,error=type(e).__name__+': '+str(e)[:250])
        for mode in ('anf','recursive','phase_boundary'):
            group=[x for x in candidates if x[0]['mode']==mode]
            if not group:continue
            feasible=[x for x in group if x[0]['feasible']]
            row,c=min(feasible or group,key=lambda x:(x[0]['prep_twoq'],x[0]['prep_depth'],x[0]['seed']))
            key=f'{N}_{mode}';rows[key]=row
            if row['feasible']:circs[key]=c
        selectable=[r for r,_ in candidates if r['feasible']]
        if selectable:
            winner=min(selectable,key=lambda r:(r['prep_twoq'],r['prep_depth'],r['mode']))
            rows[f'{N}_selected_policy']=dict(N=N,mode=winner['mode'],variant=winner['variant'],prep_twoq=winner['prep_twoq'],prep_depth=winner['prep_depth'])
        rows[f'{N}_search']=[row for row,_ in candidates]
    return rows,circs

def build(b,meta,fwd,s):
    n=2*meta['width']-3;num=b.num_qubits
    q=QuantumRegister(num,'physical');w=ClassicalRegister(1,'w');d=ClassicalRegister(n,'d')
    auxlist=meta['return_aux'] if s['endpoint']=='return' else []
    regs=[q,w,d]
    if auxlist:regs.append(ClassicalRegister(len(auxlist),'aux'))
    c=QuantumCircuit(*regs);fin=meta['final'];ini=meta['initial'];wi=meta['witness']
    assert wi not in meta['used']
    if s['endpoint']=='ramsey':
        c.h([q[i] for i in fin])
        if s['bit']:c.z([q[i] for i in fin])
    else:c.compose(fwd,qubits=list(q),inplace=True)
    # Prepare the isolated reference at the exact arithmetic boundary so
    # calibration probes and protected states share the same sensing window.
    if s['arm']!='bare':c.h(q[wi])
    active=[q[i] for i in sorted(set(meta['used'])|{wi})]
    c.barrier(active)
    if s['ticks']:c.delay(s['ticks'],active,unit='dt')
    c.barrier(active)
    if s['arm']!='bare':c.sdg(q[wi]);c.h(q[wi]);c.measure(q[wi],w[0]);c.barrier(active)
    arm=s['arm'];angles=s.get('angles')
    if arm=='mean_direct':
        for i,a in zip(fin,angles[0]):c.rz(a,q[i])
    elif arm not in ('none','bare'):
        with c.if_test((w[0],1)) as otherwise:
            for i,a in zip(fin,angles[1]):c.rz(a,q[i])
        with otherwise:
            for i,a in zip(fin,angles[0]):c.rz(a,q[i])
    c.barrier(active)
    if s['endpoint']=='ramsey':
        if s['axis']=='Y':c.sdg([q[i] for i in fin])
        c.h([q[i] for i in fin]);readout=fin
    elif s['endpoint']=='return':
        c.compose(fwd.inverse(),qubits=list(q),inplace=True);readout=ini
    else:readout=fin
    c.measure([q[i] for i in readout],d)
    if auxlist:c.measure([q[i] for i in auxlist],regs[-1])
    return c

def fit(rows,key,t,n):
    def moment(axis,w,i):
        tot=count=0
        for r in rows:
            if (r['placement'],r['ticks'],r['axis'])!=(key,t,axis):continue
            for k,v in r['joint_counts'].items():
                a,s=k.split(':')
                if w is not None and int(a)!=w:continue
                count+=v;tot+=v*(1 if int(s[n-1-i])==r['bit'] else -1)
        return (tot/count if count else 0,count)
    def est(w,i,fallback=0):
        x,nx=moment('X',w,i);y,ny=moment('Y',w,i);mag=math.hypot(x,y);ok=min(nx,ny)>=48 and mag>=.2
        return dict(angle=-math.atan2(y,x) if ok else fallback,magnitude=mag,x=x,y=y,nx=nx,ny=ny,reliable=ok)
    pool=[est(None,i) for i in range(n)]
    return dict(pooled=pool,conditional=[[est(w,i,pool[i]['angle']) for i in range(n)] for w in (0,1)])

def read(pub,s,meta):
    ds=pub.data.d.get_bitstrings();ws=['0']*SHOTS if s['arm']=='bare' else pub.data.w.get_bitstrings();assert len(ws)==len(ds)==SHOTS
    r=dict(s,joint_counts=dict(Counter(f'{w}:{d}' for w,d in zip(ws,ds))))
    if s['endpoint']=='return':
        good=[not int(x,2) for x in ds]
        if meta['return_aux']:
            aux=pub.data.aux.get_bitstrings();good=[a and not int(b,2) for a,b in zip(good,aux)]
            r['aux_zero']=sum(not int(x,2) for x in aux)/SHOTS
        r['strict_return']=sum(good)/SHOTS
        r['data_return']=sum(not int(x,2) for x in ds)/SHOTS
    elif s['endpoint']=='Z':
        pairs=[decode(int(x,2),meta['width']) for x in ds]
        r['mod_valid']=sum(a*b%(1<<meta['width'])==meta['N']%(1<<meta['width']) for a,b in pairs)/SHOTS
        r['factor_success']=sum(a*b==meta['N'] for a,b in pairs)/SHOTS
    return r

def submit(d,service,b,meta,fwds,specs,stage):
    if not specs:raise RuntimeError('All preflights blocked')
    prov=snapshot(b,OUT,stage);d[stage+'_calibration']=prov
    rows=[];cs=[];skips=[]
    random.Random(3841+len(specs)).shuffle(specs)
    for s in specs:
        key=s['placement'];m=meta[key]
        try:
            logical=attach(build(b,m,fwds[key],s),prov)
            # The arithmetic circuit is already physically routed. Freeze
            # physical index mapping to keep witness and calibration aligned.
            pm=generate_preset_pass_manager(backend=b,initial_layout=list(range(b.num_qubits)),
                optimization_level=0,routing_method='none',seed_transpiler=2075)
            isa=attach(pm.run(logical),prov)
            two,depth,used=native_stats(isa)
            for inst in isa.data:
                if len(inst.qubits)==2 and inst.operation.name!='barrier':
                    assert m['witness'] not in [isa.find_bit(q).index for q in inst.qubits]
            assert two<=2*PREP_CAP and depth<=340,(two,depth)
            assert sum(i.operation.name=='if_else' for i in isa.data)==(0 if s['arm'] in ('none','bare','mean_direct') else 1)
            for label,qc in [('logical',logical),('native',isa)]:
                with (OUT/f"{s['name']}_{label}.qpy").open('wb') as f:qpy.dump(qc,f)
            rows.append(dict(s,native_twoq=two,depth=depth));cs.append(isa)
        except Exception as e:
            skips.append(dict(s,reason=type(e).__name__+': '+str(e)[:250]))
    d[stage+'_preflight']=rows;d[stage+'_skipped']=skips
    d['circuit_sha256']={p.name:sha256(p) for p in OUT.glob('*.qpy')};save(d)
    if not cs:raise RuntimeError(f'All {stage} circuits blocked: {skips[:1]}')
    sampler=SamplerV2(mode=b,options={'max_execution_time':CAP,'dynamical_decoupling':{'enable':False},
        'twirling':{'enable_gates':False,'enable_measure':False}})
    assert assert_open_plan_submission(service,b)['open_plan_verified']
    d['status']=stage.upper()+'_SUBMISSION_ATTEMPT';save(d)
    job=sampler.run(cs,shots=SHOTS);d[stage+'_job_id']=job.job_id();save(d)
    print(json.dumps(dict(stage=stage,job_id=job.job_id())),flush=True)
    result=job.result(timeout=600);assert len(result)==len(cs)
    out=[read(p,s,meta[s['placement']]) for p,s in zip(result,rows)]
    d[stage+'_results']=out;save(d)
    print(json.dumps(dict(stage=stage,results=out),default=str),flush=True)
    return out

def main():
    d=dict(experiment='CCI_phase_boundary_reuse',research_lead='Chase Lunsford / CaMaLabs',
      utc=datetime.now(timezone.utc).isoformat(),git_sha=os.getenv('GITHUB_SHA'),workflow_run=os.getenv('GITHUB_RUN_ID'),
      status='PREFLIGHT_PENDING',paid_runtime_authorized=False,max_jobs=2,max_execution_time_seconds_per_job=CAP,
      shots_per_circuit=SHOTS,simulator_fallback=False,no_postselection=True,no_intentional_witness_entanglement=True,
      prep_twoq_cap=PREP_CAP,extended_prep_cap=EXTENDED_PREP_CAP,echo_twoq_cap=2*PREP_CAP,scope='relative-phase carry gates with exact phase restoration at selected quotient boundaries; original and recursive controls; no measurements within preparation')
    save(d)
    if os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':return block(d,'No automatic retries')
    token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
    if not token:return block(d,'Missing IBM credential')
    opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
    inst=os.getenv('IBM_QUANTUM_INSTANCE','').strip()
    if inst:opts['instance']=inst
    try:
        d['ideal']={N:verify_case(N,w) for N,w in CASES}
        service=QiskitRuntimeService(**opts);assert_open_plan_submission(service)
        b=service.backend('ibm_fez')
        if b.configuration().simulator is not False or not b.status().operational:return block(d,'Fez unavailable')
        assert_open_plan_submission(service,b)
        meta,fwds=placements(b);d['placements']=meta;d['prior_empirical_sha256']=sha256(PRIOR);save(d)
        print(json.dumps(dict(placements=meta),default=str),flush=True)
        t=round(10e-6/float(b.dt)/16)*16;d['idle_ticks']=t
        training=[]
        for key in fwds:
            n=2*meta[key]['width']-3
            for bit in (0,1):
                for axis in ('X','Y'):
                    training.append(dict(name=f'train_{key}_{bit}_{axis}',placement=key,ticks=t,bit=bit,axis=axis,
                        endpoint='ramsey',arm='identity',angles=[[ZERO]*n,[-ZERO]*n]))
        rows=submit(d,service,b,meta,fwds,training,'train')
        fits={}
        for key in fwds:
            rr=[r for r in rows if r['placement']==key]
            if len(rr)==4:fits[key]=fit(rows,key,t,2*meta[key]['width']-3)
        d['phase_fits']=fits;save(d)
        val=[]
        for key in fwds:
            n=2*meta[key]['width']-3
            for endpoint in ('Z','return'):
                val.append(dict(name=f'val_{key}_{endpoint}_zero',placement=key,ticks=0,endpoint=endpoint,arm='bare'))
                val.append(dict(name=f'val_{key}_{endpoint}_none',placement=key,ticks=t,endpoint=endpoint,arm='none'))
                if endpoint=='return':
                    val.append(dict(name=f'val_{key}_{endpoint}_bare_delay',placement=key,ticks=t,endpoint=endpoint,arm='bare'))
                    val.append(dict(name=f'val_{key}_{endpoint}_identity',placement=key,ticks=t,endpoint=endpoint,arm='identity',angles=[[ZERO]*n,[-ZERO]*n]))
                if key in fits:
                    f=fits[key];pool=[x['angle'] for x in f['pooled']]
                    glob=[[x['angle'] for x in a] for a in f['conditional']]
                    for arm,angles in [('mean_direct',[pool,pool]),('mean_matched',[pool,[a+2*math.pi for a in pool]]),('gpa',glob)]:
                        if endpoint=='Z' and arm!='gpa':continue
                        val.append(dict(name=f'val_{key}_{endpoint}_{arm}',placement=key,ticks=t,endpoint=endpoint,arm=arm,angles=angles))
        submit(d,service,b,meta,fwds,val,'validate')
        d['status']='MEASURED_REAL_QPU';save(d);print(json.dumps(d,default=str),flush=True);return 0
    except Exception as e:
        d.update(status='STOPPED_NO_RETRY',reason=type(e).__name__+': '+str(e)[:400]);save(d)
        print(json.dumps(d,default=str),flush=True);return 1
if __name__=='__main__':raise SystemExit(main())
