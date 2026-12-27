"""CCI recursion-specific carry-prefix reflection compression.

Compile the exact state after the first partial predicate into a standalone
weighted decision-diagram preparation. No final-product predicate enters
the preparation or its angle generation. Compare with ordinary and
prefix-seeded Grover; the latter has exactly the same mathematical state.
Classical model counting is explicitly accounted for, not an oracle-speedup claim.
"""
import argparse, math, json, time, functools
from collections import Counter
import numpy as np
from qiskit import QuantumCircuit
from qiskit.circuit.library import RYGate, UCRYGate, StatePreparation
import qrr_cci_winning_fez as h
import qrr_cci_winning_reintegration as e
from qrr_cci_sparse_verify import sparse

def emit(**x):print(json.dumps(x,default=str),flush=True)
def pred(acc,w,N,end):
    f=h.ONE
    for k in range(w,w+end):
        f=h.mul(f,acc[k] if N>>k&1 else h.xor(h.ONE,acc[k]))
    return f
def restrict(f,bit,value):
    t=1<<bit;out=set()
    for m in f:
        if m&t:
            if value:out.symmetric_difference_update((m^t,))
        else:out.symmetric_difference_update((m,))
    return frozenset(out)
class Diagram:
    def __init__(self,f,r):
        self.r=r;self.f=f;self.edges={};self.unique={};self.next=2;self.calls=0
        self.root=self.make(f,r-1)
    @functools.lru_cache(None)
    def make(self,f,i):
        self.calls+=1
        if not f:return 0
        if f==h.ONE:return 1
        assert i>=0
        a=self.make(restrict(f,i,0),i-1);b=self.make(restrict(f,i,1),i-1)
        if a==b:return a
        key=i,a,b
        if key not in self.unique:
            self.unique[key]=self.next;self.edges[self.next]=key;self.next+=1
        return self.unique[key]
    def child(self,node,i,value):
        if node<2:return node
        j,a,b=self.edges[node];assert j<=i
        return (b if value else a) if j==i else node
    @functools.lru_cache(None)
    def count(self,node,i):
        if node<2:return node*(1<<(i+1))
        assert i>=0
        return sum(self.count(self.child(node,i,v),i-1) for v in (0,1))
    def evaluate(self,x):
        node=self.root
        for i in reversed(range(self.r)):node=self.child(node,i,(x>>i)&1)
        return node
    def weights(self,g,b):
        a=[]
        for x in range(1<<self.r):a.append(g if self.evaluate(x) else b)
        return np.array(a,dtype=float)
    def angle_tables(self,g,b):
        # Conditional rotations are derived analytically from weighted BDD
        # model counts; neither factor labels nor the full predicate are used.
        tables=[];nodes=[self.root]
        for i in reversed(range(self.r)):
            ctl=self.r-1-i
            ang=np.zeros(1<<ctl)
            nxt=[None]*(2*len(nodes))
            for j,node in enumerate(nodes):
                masses=[]
                for v in (0,1):
                    sub=self.child(node,i,v);c=self.count(sub,i-1)
                    masses.append(c*g*g+((1<<i)-c)*b*b)
                    nxt[j+(v<<ctl)]=sub
                ang[j]=2*math.atan2(math.sqrt(masses[1]),math.sqrt(masses[0])) if sum(masses)>1e-26 else 0
            tables.append((i,ang));nodes=nxt
        return tables

def weighted_prep(w,diagram,g,b,method):
    r=w-2;q=QuantumCircuit(2*w);vec=diagram.weights(g,b)
    if method=="isometry":
        q.append(StatePreparation(vec,normalize=False),range(1,w-1));return q
    for i,angles in diagram.angle_tables(g,b):
        target=i+1
        # Table index's lowest bit denotes the highest prior control.
        ctrls=list(range(w-2,i+1,-1))
        assert len(angles)==1<<len(ctrls)
        if np.max(abs(angles-angles[0]))<1e-12:
            q.ry(float(angles[0]),target);continue
        if method=="mux":
            q.append(UCRYGate(angles.tolist()),[target]+ctrls)
        elif method=="mobius":
            a=angles.copy()
            for j in range(len(ctrls)):
                for k in range(len(a)):
                    if k>>j&1:a[k]-=a[k^(1<<j)]
            for mask,v in enumerate(a):
                if abs(v)<1e-12:continue
                bits=[x for j,x in enumerate(ctrls) if mask>>j&1]
                if not bits:q.ry(float(v),target)
                else:q.append(RYGate(float(v)).control(len(bits)),bits+[target])
        else:raise ValueError(method)
    signs=([1 if a< -1e-12 else 0 for a in vec])
    q.compose(h.phase(w,h.anf(signs,r)),inplace=True)
    return q
def weight_values(M,c,rounds):
    theta=math.asin(math.sqrt(c/M))
    return (math.sin((2*rounds+1)*theta)/math.sqrt(c) if c else 0.,
            math.cos((2*rounds+1)*theta)/math.sqrt(M-c) if c<M else 0.)
def verify_prep(q,expected,w):
    st,_,_=sparse(q)
    p={i<<1:a for i,a in enumerate(expected) if abs(a)>1e-12}
    overlap=sum(np.conj(v)*st.get(k,0) for k,v in p.items())
    assert abs(abs(overlap)-1)<1e-8,(abs(overlap),w)
    return float(max(abs(st.get(k,0)-overlap/abs(overlap)*p.get(k,0)) for k in set(st)|set(p)))
def finish(w,P,oracle,qq,rounds):
    q=P.copy();Z=e.mark(2*w,list(range(1,w-1)),0)
    for _ in range(rounds):
        q.compose(oracle,inplace=True);q.compose(P.inverse(),inplace=True);q.compose(Z,inplace=True);q.compose(P,inplace=True)
    q.compose(h.readout(w,qq),inplace=True);return q
def ideal_three(M,c,r1,r2):
    g,b=weight_values(M,c,r1)
    a=np.array([b*math.sqrt(M-c),g*math.sqrt(c-2),g*math.sqrt(2)])
    prev=a.copy()
    for _ in range(r2):
        a[2]*=-1;a=2*prev*np.dot(prev,a)-a
    return float(a[2]**2)
def audit(w,N):
    start=time.monotonic();qq,acc,_,sec=h.polynomials(w,N);M=1<<(w-2);O=h.phase(w,pred(acc,w,N,w))
    # One canonical coherent readout for all arms. Compile actual complete
    # circuits rather than only summing component estimates.
    theta=math.asin(math.sqrt(2/M));kmax=max(0,round(math.pi/(4*theta)-.5))
    grover=[]
    for k in range(kmax+1):
        q=finish(w,h.init(w),O,qq,k);p=math.sin((2*k+1)*theta)**2
        c=e.count(q,level=3);grover.append(dict(rounds=k,success=p,**c,expected=c["cx"]/p if p>1e-15 else None))
    pinned=w//2
    gp=min((z for z in grover if z["expected"] is not None),key=lambda z:z["expected"])
    # Prefix lengths and rounds predeclared; choose by modeled counts and
    # circuit costs. No factor identities are used in this selection.
    rows=[]
    for end in range(1,w):
        began=time.monotonic();f=pred(acc,w,N,end);diagram=Diagram(f,w-2);c=diagram.count(diagram.root,w-3)
        assert 2<=c<=M
        # An early prefix with exactly two satisfying entries is sufficient
        # given the declared two-solution domain. This is counted separately
        # and is equally available to the Grover control.
        if c==2:
            short=h.phase(w,f);q=finish(w,h.init(w),short,qq,kmax)
            s=e.count(q,level=3);expected_s=math.sin((2*kmax+1)*theta)**2
            m=h.ideal_check(w,N,((w,kmax),),q)
            emit(kind="prefix_saturation_control",N=N,width=w,prefix=end,count=c,diagram_nodes=len(diagram.edges),model_count_calls=diagram.calls,success=m["ideal_success"],short_grover=s,full_grover=grover[kmax],shared_optimization=True,classical_seconds=time.monotonic()-began)
        # Avoid redundant rounds: by design both methods use one partial
        # stage reflection and one full stage reflection for this audit.
        g,b=weight_values(M,c,1);expected_vec=diagram.weights(g,b);assert abs(np.linalg.norm(expected_vec)-1)<1e-9
        success=ideal_three(M,c,1,1)
        if end!=pinned and success<.9:continue
        polys={end:f,w:pred(acc,w,N,w)}
        schedule=((end,1),(w,1))
        rec=h.build(w,N,schedule,qq,polys)
        oldstats=e.count(rec,level=3)
        oldcheck=h.ideal_check(w,N,schedule,rec);assert abs(oldcheck["ideal_success"]-success)<1e-8
        variants=[]
        for method in ("mux","mobius","isometry"):
            P=weighted_prep(w,diagram,g,b,method)
            err=verify_prep(P,expected_vec,w)
            compact=finish(w,P,O,qq,1)
            newcheck=h.ideal_check(w,N,schedule,compact)
            assert abs(newcheck["ideal_success"]-success)<1e-8
            stats=e.count(compact,level=3)
            variants.append((stats,method,compact,err,newcheck))
        stats,method,compact,err,newcheck=min(variants,key=lambda x:(x[0]["cx"],x[0]["depth"]))
        threshold=[g for g in grover if g["success"]>=success-1e-9]
        matched=min(threshold,key=lambda x:x["cx"]) if threshold else None
        rec_route=e.count(rec,topology=True,level=3);new_route=e.count(compact,topology=True,level=3)
        row=dict(kind="recursive_reflection_compression",N=N,width=w,prefix=end,prefix_count=c,candidate_count=M,diagram_nodes=len(diagram.edges),model_count_calls=diagram.calls,partial_anf_terms=len(f),full_anf_terms=len(polys[w]),bounded_classical_table_entries=M,success=success,pinned_schedule=end==pinned,old_recursive=oldstats,compressed_reflection=stats,old_linear_route=rec_route,new_linear_route=new_route,method=method,all_variants=[dict(method=t[1],**t[0]) for t in variants],max_prep_amplitude_error=err,full_amplitude_error=newcheck["amplitude_error"],grover_expected_optimal=gp,grover_at_same_confidence=matched,expected_cx=stats["cx"]/max(success,1e-15),prefix_seeded_grover_equivalent=True,shared_arithmetic_synthesis_seconds=sec,stage_synthesis_and_compile_seconds=time.monotonic()-began,simulator_only=True)
        emit(**row);rows.append(row)
    assert rows
    eligible=[x for x in rows if x["success"]>=.98]
    best=min(eligible,key=lambda x:x["expected_cx"]) if eligible else max(rows,key=lambda x:x["success"])
    emit(kind="summary",N=N,width=w,pinned=next(x for x in rows if x["pinned_schedule"]),selected_by_model_cost=best,grover_frontier=grover,wall_seconds=time.monotonic()-start,simulator_only=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--width",type=int,required=True);p.add_argument("--N",type=int,required=True);a=p.parse_args();audit(a.width,a.N)
