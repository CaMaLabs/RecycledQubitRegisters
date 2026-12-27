"""Nested carry annulus phase words: optimize CCI's extra arithmetic predicates.

Only fixed pi phase flips and uniform reflections. Search in the exact
three-class amplitude subspace from counts (M, prefix count, two marked).
Full-product values are used only in symbolic oracle construction and
independent factor readout verification. No optimized numerical angles.
"""
import argparse,math,json,time,itertools
import numpy as np
from qiskit import QuantumCircuit
import qrr_cci_winning_fez as h
import qrr_cci_winning_reintegration as e
from qrr_cci_reflection_compression import Diagram,pred
from qrr_cci_sparse_verify import sparse

def emit(**d):print(json.dumps(d,default=str),flush=True)
def build(w,qq,ops,word):
    q=h.init(w);Z=e.mark(2*w,list(range(1,w-1)),0)
    H=h.init(w)
    for key in word:
        q.compose(ops[key],inplace=True)
        q.compose(H.inverse(),inplace=True);q.compose(Z,inplace=True);q.compose(H,inplace=True)
    q.compose(h.readout(w,qq),inplace=True);return q
def measure_success(w,N,q):
    st,peak,gates=sparse(q)
    p=0.
    for z,a in st.items():
        x=z&((1<<w)-1);y=z>>w
        if x*y==N and x>1 and y>1:p+=abs(a)**2
    return float(p),peak
def audit(w,N):
    start=time.monotonic();qq,acc,_,secs=h.polynomials(w,N);M=1<<(w-2)
    full=pred(acc,w,N,w)
    F=h.phase(w,full)
    theta=math.asin(math.sqrt(2/M));kmax=max(0,round(math.pi/(4*theta)-.5))
    grover=[]
    for k in range(kmax+1):
        q=build(w,qq,{"F":F},"F"*k);cost=e.count(q,level=3)
        p=math.sin((2*k+1)*theta)**2
        grover.append(dict(word="F"*k,success=p,**cost,expected=cost["cx"]/max(p,1e-15)))
    gp=min(grover,key=lambda x:x["expected"]);base=grover[0]["cx"]
    # D is the exact rank reflection. Cost model uses identical primitive
    # counts for each candidate; complete compilation is done on finalists.
    H=h.init(w);Z=e.mark(2*w,list(range(1,w-1)),0)
    D=H.inverse().compose(Z).compose(H);dc=e.count(D,level=3)["cx"]
    candidates=[];prefix_meta=[]
    for end in range(1,w):
        f=pred(acc,w,N,end);B=Diagram(f,w-2);c=B.count(B.root,w-3)
        assert 2<=c<=M
        if c in (2,M):
            # A saturated prefix is a shared shortcut; not unique CCI evidence.
            prefix_meta.append(dict(prefix=end,count=c,shared_saturation=True));continue
        P=h.phase(w,f);A=h.phase(w,h.xor(f,full));ops=dict(P=P,F=F,A=A)
        costs={key:e.count(q,level=3)["cx"]+dc for key,q in ops.items()}
        init=np.sqrt(np.array([M-c,c-2,2])/M)
        signs={"P":np.array([1,-1,-1]),"F":np.array([1,1,-1]),"A":np.array([1,-1,1])}
        def step(a,k):
            b=a*signs[k];return 2*init*np.dot(init,b)-b
        def canonical(a):
            z=a.copy()
            if z[np.argmax(abs(z))]<0:z=-z
            return tuple(np.round(z,12))
        # Keep a diverse beam over costs, success and amplitude geometry.
        # Search only against the ordinary Grover first-maximum budget plus
        # a small tolerance for imperfect component-to-full compilation.
        limit=max(grover[-1]["cx"]*1.2,base+sum(costs.values()))
        beam=[("",init,base)];seen={canonical(init):base};hits=[]
        for depth in range(1,min(20,2*kmax+8)+1):
            new=[]
            for word,a,cost in beam:
                for key in ("P","F","A"):
                    nc=cost+costs[key]
                    if nc>limit:continue
                    b=step(a,key);idx=canonical(b)
                    if nc>=seen.get(idx,math.inf):continue
                    seen[idx]=nc;nw=word+key;prob=float(b[-1]**2)
                    rec=(nw,b,nc)
                    if prob>=.9 and "P" in nw or prob>=.9 and "A" in nw:hits.append(rec)
                    new.append(rec)
            if not new:break
            # Keep least-cost samples and strongest successes, not only
            # high final probability; retain distinct geometry for escape.
            low=sorted(new,key=lambda x:x[2])[:250]
            high=sorted(new,key=lambda x:(-x[1][-1]**2,x[2]))[:500]
            efficient=sorted(new,key=lambda x:x[2]/max(x[1][-1]**2,1e-12))[:350]
            byword={x[0]:x for x in low+high+efficient};beam=list(byword.values())
        # Include the pinned original recursive algebraic word. Its D is
        # the uniform reflection; expansion uses no numeric angles.
        original_word="PFP P".replace(" ","")
        a=init.copy()
        for key in original_word:a=step(a,key)
        # Actual recursion equivalence is independently measured below.
        original=h.build(w,N,((end,1),(w,1)),qq,{end:f,w:full})
        old_p,_=measure_success(w,N,original)
        if abs(float(a[-1]**2)-old_p)>1e-8:
            original_word="PFPP" # explicit provenance, no silent selection
            assert False,(N,end,old_p,float(a[-1]**2))
        hits.sort(key=lambda x:(x[2]/max(x[1][-1]**2,1e-12),-x[1][-1]**2,x[0]))
        best=[]
        for threshold in (.90,.98,.99):
            eligible=[x for x in hits if x[1][-1]**2>=threshold]
            for x in sorted(eligible,key=lambda x:x[2]/max(x[1][-1]**2,1e-12))[:3]:
                if x[0] not in [i[0] for i in best]:best.append(x)
        for word,a,cost in best:
            q=build(w,qq,ops,word);prob,peak=measure_success(w,N,q);assert abs(prob-a[-1]**2)<1e-8
            cx=e.count(q,level=3);eligible=[x for x in grover if x["success"]>=prob-1e-9]
            matched=min(eligible,key=lambda x:x["cx"]) if eligible else None
            row=dict(kind="candidate",N=N,width=w,prefix=end,prefix_count=c,word=word,success=prob,full_queries=word.count("F"),prefix_queries=word.count("P"),annulus_queries=word.count("A"),all_to_all=cx,expected_cx=cx["cx"]/prob,component_prediction=cost,matched_grover=matched,optimal_expected_grover=gp,oracle_component_cost=costs,diagram_nodes=len(B.edges),classical_model_count_calls=B.calls,simulator_only=True,peak=peak)
            emit(**row);candidates.append(row)
        prefix_meta.append(dict(prefix=end,count=c,states_explored=len(seen),hits=len(hits),original_recursive_success=old_p,primitive_component_cost=costs))
    # A win is at matched high-confidence gate cost, not just more success
    # than an under-amplified Grover run. Include expected cost separately.
    wins=[x for x in candidates if x["success"]>=.98 and x["matched_grover"] and x["all_to_all"]["cx"]<x["matched_grover"]["cx"]]
    best=min(wins,key=lambda x:x["expected_cx"]) if wins else min(candidates,key=lambda x:x["expected_cx"],default=None)
    emit(kind="summary",N=N,width=w,selected=best,high_confidence_gate_wins=len(wins),grover_frontier=grover,prefixes=prefix_meta,component_classical_seconds=secs,wall_seconds=time.monotonic()-start,simulator_only=True,scope="bounded symbolic oracle synthesis; hybrid prefix marker also accessible to generalized Grover")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--width",type=int,required=True);p.add_argument("--N",type=int,required=True);a=p.parse_args();audit(a.width,a.N)
