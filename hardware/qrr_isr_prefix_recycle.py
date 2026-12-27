"""Coherent ISR phase using recursively conditioned, recycled prefix flags.
No angles fitted to sampled states: analytical uniform error bounds on each
dyadic interval; x=0 has phase zero. Compare constant/affine leaf policies
and shared sibling flags. Every scratch qubit is uncomputed before exit.
"""
import argparse,math,json
from functools import lru_cache
import numpy as np

def leaf(lo,hi,alpha,tol,affine):
    if lo==0:
        return (0.,0.,0.) if hi==0 else None
    f=lambda x:alpha/math.sqrt(x)
    if lo==hi:return f(lo),0.,0.
    a=(f(lo)+f(hi))/2;b=0.;err=(f(lo)-f(hi))/2
    if affine:
        slope=(f(hi)-f(lo))/(hi-lo)
        x=min(hi,max(lo,(alpha/(-2*slope))**(2/3)))
        gap=f(lo)+slope*(x-lo)-f(x)
        if gap/2<err:a,b,err=f(lo)-gap/2,slope,gap/2
    return (a,b,err) if err<=tol else None

def plan(w,alpha,tol,affine,weight=1):
    # Cost proxy: CP is 2 CX and 3 RZ; one shared pair of RCCX plus two
    # CNOTs switches the sibling flags (8 CX), minimizing phase count too.
    @lru_cache(None)
    def rec(lo,s):
        choices=[]
        for af in ([False,True] if affine else [False]):
            v=leaf(lo,lo+(1<<s)-1,alpha,tol,af)
            if v is not None:
                a,b,e=v;n=s if b else 0
                cost=weight*(int(abs(a)>1e-15)+3*n)+2*n
                choices.append((cost,('leaf',lo,s,a,b,e)))
        if s:
            c0,t0=rec(lo,s-1);c1,t1=rec(lo+(1<<(s-1)),s-1)
            choices.append((c0+c1+(8 if s<w else 0),('split',lo,s,t0,t1)))
        return min(choices,key=lambda x:x[0])
    return rec(0,w)[1]

def leaves(t):
    if t[0]=='leaf':return [t]
    return leaves(t[3])+leaves(t[4])

def approx(t,w,alpha,tol):
    goal=np.zeros(1<<w);goal[1:]=alpha/np.sqrt(np.arange(1,1<<w))
    pred=np.zeros_like(goal)
    for _,lo,s,a,b,e in leaves(t):
        pred[lo:lo+(1<<s)]=a+b*np.arange(1<<s)
    assert pred[0]==0 and max(abs(goal-pred))<=tol+1e-12
    return goal,pred

def build(t,w,shared):
    from qiskit import QuantumCircuit
    from qiskit.circuit.library import RCCXGate
    max_depth=max(w-s for _,_,s,*_ in leaves(t))
    q=QuantumCircuit(w+max(0,max_depth-1))
    def visit(t,flag,depth):
        typ,lo,s,*rest=t
        if typ=='leaf':
            a,b,_=rest
            if abs(a)>1e-15:
                if flag is None:q.global_phase+=a
                else:q.p(a,flag)
            if b:
                for i in range(s):
                    if flag is None:q.p(b*(1<<i),i)
                    else:q.cp(b*(1<<i),i,flag)
            return
        l,h=rest;bit=s-1
        if flag is None:
            visit(h,bit,1);q.x(bit);visit(l,bit,1);q.x(bit)
        elif shared:
            a=w+depth-1;triple=[flag,bit,a]
            q.append(RCCXGate(),triple);visit(h,a,depth+1)
            q.cx(flag,a);visit(l,a,depth+1);q.cx(flag,a)
            q.append(RCCXGate().inverse(),triple)
        else:
            a=w+depth-1;triple=[flag,bit,a]
            q.append(RCCXGate(),triple);visit(h,a,depth+1)
            q.append(RCCXGate().inverse(),triple);q.x(bit)
            q.append(RCCXGate(),triple);visit(l,a,depth+1)
            q.append(RCCXGate().inverse(),triple);q.x(bit)
    visit(t,None,0)
    return q

def verify_basis(q,w,pred):
    # Exact monomial gate matrices on every input basis word simultaneously;
    # detects unwanted relative phases and dirty ancillas, not just marginals.
    xs=np.arange(1<<w,dtype=np.int64);state=xs.copy()
    amp=np.full(len(xs),np.exp(1j*float(q.global_phase)),dtype=complex)
    for ins in q.data:
        wires=[q.find_bit(a).index for a in ins.qubits]
        ix=np.zeros(len(xs),dtype=np.int64)
        for j,b in enumerate(wires):ix|=((state>>b)&1)<<j
        m=np.asarray(ins.operation.to_matrix())
        dst=np.argmax(abs(m),axis=0);val=m[dst,np.arange(len(dst))]
        assert np.max(abs(abs(val)-1))<1e-10
        amp*=val[ix]
        for j,b in enumerate(wires):
            state=(state&~(1<<b))|(((dst[ix]>>j)&1)<<b)
    assert np.array_equal(state,xs)
    e=float(max(abs(amp-np.exp(1j*pred))))
    assert e<1e-7,e
    return e

def audit(w,alpha,tol):
    from qiskit import transpile
    from qiskit.quantum_info import Statevector
    from qiskit import QuantumCircuit
    for name,af,shared in [('prefix_constant',False,True),('prefix_affine_independent',True,False),('prefix_affine_recycled',True,True)]:
        t=plan(w,alpha,tol,af);target,pred=approx(t,w,alpha,tol)
        q=build(t,w,shared);e=verify_basis(q,w,pred)
        native=transpile(q,basis_gates=['cx','rz','sx','x'],optimization_level=3,seed_transpiler=2065,approximation_degree=1.)
        native_error=None
        if w<=8:
            u=QuantumCircuit(q.num_qubits);u.h(range(w));u.compose(native,inplace=True)
            v=Statevector.from_instruction(u).data*np.sqrt(1<<w)
            v*=np.exp(-1j*np.angle(v[0]))
            native_error=float(max(np.max(abs(v[:1<<w]-np.exp(1j*pred))),np.max(abs(v[1<<w:]),initial=0)))
            assert native_error<1e-7
        print(json.dumps(dict(audit='ISR_prefix_recycle',width=w,alpha=alpha,tolerance=tol,mode=name,
            leaves=len(leaves(t)),max_phase_error_rad=float(max(abs(target-pred))),
            uniform_state_fidelity=float(abs(np.mean(np.exp(1j*(target-pred))))**2),
            ancillas=q.num_qubits-w,logical_basis_checks=1<<w,logical_phase_error=e,native_state_error=native_error,
            native_cx=int(native.count_ops().get('cx',0)),rotations=int(native.count_ops().get('rz',0)),
            native_depth=native.depth(),measurements=0,zero_phase_error=float(abs(pred[0])),
            scratch_clean=True,no_postselection=True)),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--width',type=int,required=True);a=p.parse_args()
    for alpha in (1.,math.pi):
        for tol in (.02,.005,.001):audit(a.width,alpha,tol)
