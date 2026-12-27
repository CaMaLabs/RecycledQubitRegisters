"""Ancilla-free ISR hybrid: sparse Walsh tail + coherent low-prefix echo.

The target is alpha/sqrt(x) for x>0 and identity at x=0. A public
dyadic split removes the sharp small-x variation before Walsh truncation.
The low-prefix correction is exact. Borrowed-data relative permutations
are used only inside a compute/RZ/uncompute echo, so phases cancel.
No phase measurement, postselection, or clean workspace.
"""
import argparse,math,json,inspect
import numpy as np

def fwht(v):
    a=np.array(v,dtype=float,copy=True);h=1
    while h<len(a):
        z=a.reshape(-1,2*h);u=z[:,:h].copy();v=z[:,h:].copy()
        z[:,:h]=u+v;z[:,h:]=u-v;h*=2
    return a

def sparse_tail(target,tol):
    N=len(target);coeff=fwht(target)/N;out=np.zeros(N)
    # Anchor the phase of x=0 exactly, not merely up to a global phase.
    out[0]=target[0];pred=np.full(N,target[0]);xs=np.arange(N)
    parity=np.array([i.bit_count()&1 for i in range(N)],dtype=np.int8)
    for m in sorted(range(1,N),key=lambda m:(-abs(coeff[m]),m)):
        if np.max(abs(pred-target))<=tol+1e-13:break
        c=coeff[m];out[m]=c;out[0]-=c
        odd=parity[xs&m]
        pred-=2*c*odd
    assert np.max(abs(pred-target))<=tol+1e-10
    assert abs(pred[0]-target[0])<1e-10
    assert np.max(abs(fwht(out)-pred))<1e-10
    return out,pred

def split_target(w,alpha,tol,k):
    x=np.arange(1<<w);goal=np.zeros(len(x));goal[1:]=alpha/np.sqrt(x[1:])
    if not k:tail=goal.copy();delta=None
    else:
        T=1<<k;tail=alpha/np.sqrt(np.maximum(x,T));delta=goal[:T]-tail[:T]
    c,pred=sparse_tail(tail,tol)
    local=None if delta is None else fwht(delta)/len(delta)
    if local is not None:
        pred[:len(delta)]+=fwht(local)
    assert abs(pred[0])<1e-10 and np.max(abs(pred-goal))<=tol+1e-10
    return c,local,goal,pred

def bitlist(m):return [i for i in range(m.bit_length()) if m>>i&1]

def gray_index(x):
    y=0
    while x:y^=x;x>>=1
    return y

def parity_schedule(c):
    groups={}
    for m in range(1,len(c)):
        if abs(c[m])<=1e-16:continue
        p=m.bit_length()-1;groups.setdefault(p,[]).append(m^(1<<p))
    for pivot,masks in sorted(groups.items()):
        gray=sorted(masks,key=gray_index)
        def cost(v):return sum((a^b).bit_count() for a,b in zip([0]+v,v+[0]))
        if len(masks)<=256:
            todo=set(masks);now=0;greedy=[]
            while todo:
                z=min(todo,key=lambda z:((now^z).bit_count(),z));todo.remove(z);greedy.append(z);now=z
            gray=min([gray,greedy],key=cost)
        yield pivot,[(m,float(c[m|(1<<pivot)])) for m in gray]

def relative_permutation(q,ctrl,t,mode):
    from qiskit.circuit.library import RCCXGate,RC3XGate
    n=len(ctrl)
    if n==0:q.x(t);return
    if n==1:q.cx(ctrl[0],t);return
    if n==2:q.append(RCCXGate(),ctrl+[t]);return
    if n==3:q.append(RC3XGate(),ctrl+[t]);return
    spare=[i for i in range(q.num_qubits) if i not in ctrl and i!=t]
    if not spare or mode=='direct':
        q.mcx(ctrl,t);return
    # Dirty helper may be entangled and initially arbitrary. As a basis
    # permutation the commutator is exact, even with relative-phase gates.
    # The surrounding echo runs the inverse of the WHOLE permutation.
    d=spare[0];mid=n//2;a,b=ctrl[:mid],ctrl[mid:]
    relative_permutation(q,a,d,mode);relative_permutation(q,b+[d],t,mode)
    relative_permutation(q,a,d,mode);relative_permutation(q,b+[d],t,mode)

def echo(q,theta,ctrl,t,mode):
    from qiskit import QuantumCircuit
    if abs(theta)<=1e-16:return
    if not ctrl:q.rz(theta,t);return
    u=QuantumCircuit(q.num_qubits);relative_permutation(u,ctrl,t,mode)
    q.rz(theta/2,t);q.compose(u,inplace=True)
    q.rz(-theta/2,t);q.compose(u.inverse(),inplace=True)

def prefix_phase(q,theta,ctrl,mode):
    if abs(theta)<1e-16:return
    if not ctrl:q.global_phase+=theta;return
    if len(ctrl)==1:q.p(theta,ctrl[0]);return
    # P_k(theta) = P_{k-1}(theta/2) * C^{k-1}RZ(theta).
    prefix_phase(q,theta/2,ctrl[:-1],mode)
    echo(q,theta,ctrl[:-1],ctrl[-1],mode)

def build(w,coeff,local,mode):
    from qiskit import QuantumCircuit
    q=QuantumCircuit(w);q.global_phase=float(coeff[0])
    def parity_ops(coeff,ctrl):
        # Within a parity-pivot group, the complete network is diagonal
        # and each parity contains the pivot. One borrowed permutation
        # echo therefore conditions the entire group, not every rotation.
        for p,items in parity_schedule(coeff):
            def layer(scale):
                cur=0
                for m,c in items:
                    for i in bitlist(cur^m):q.cx(i,p)
                    q.rz(-2*c*scale,p);cur=m
                for i in bitlist(cur):q.cx(i,p)
            if not ctrl:layer(1.)
            else:
                u=QuantumCircuit(w);relative_permutation(u,ctrl,p,mode)
                layer(.5);q.compose(u,inplace=True)
                layer(-.5);q.compose(u.inverse(),inplace=True)
    parity_ops(coeff,[])
    if local is not None:
        k=(len(local)-1).bit_length()
        ctrl=list(range(k,w))
        for i in ctrl:q.x(i)
        prefix_phase(q,float(local[0]),ctrl,mode);parity_ops(local,ctrl)
        for i in reversed(ctrl):q.x(i)
    return q

def verify(q,pred):
    from qiskit import QuantumCircuit
    from qiskit.quantum_info import Statevector
    w=q.num_qubits;u=QuantumCircuit(w);u.h(range(w));u.compose(q,inplace=True)
    v=Statevector.from_instruction(u).data*np.sqrt(1<<w)
    v*=np.exp(-1j*np.angle(v[0]))
    return float(np.max(abs(v-np.exp(1j*pred))))

def audit(w,alpha,tol):
    from qiskit import transpile
    configs=[]
    # Always include the same anchored sparse-Walsh baseline. The cutoff
    # is chosen by compiled resources only, never by a successful answer.
    for k in [0]+list(range(1,min(6,w-1)+1)):
        coeff,local,goal,pred=split_target(w,alpha,tol,k)
        for mode in (['direct'] if not k else ['direct','borrow']):
            q=build(w,coeff,local,mode)
            e=verify(q,pred);assert e<1e-7,(w,k,mode,e)
            kw=dict(basis_gates=['cx','rz','sx','x'],approximation_degree=1.,seed_transpiler=2065)
            if 'qubits_initially_zero' in inspect.signature(transpile).parameters:kw['qubits_initially_zero']=False
            native=None;ne=None
            for level in (3,1,0):
                c=transpile(q,**dict(kw,optimization_level=level));err=verify(c,pred)
                if err<1e-7 and (native is None or (c.count_ops().get('cx',0)+c.count_ops().get('rz',0),c.depth())<(native.count_ops().get('cx',0)+native.count_ops().get('rz',0),native.depth())):
                    native=c;ne=err;selected_level=level
                if level==3 and err<1e-7:break
            assert native is not None,(w,k,mode,'native equality failed')
            row=dict(audit='ISR_hybrid_echo',width=w,alpha=alpha,tolerance=tol,cutoff=(1<<k) if k else 0,
                     mode=mode,tail_terms=int(np.count_nonzero(abs(coeff[1:])>1e-16)),
                     correction_terms=int(np.count_nonzero(abs(local)>1e-16)) if local is not None else 0,
                     native_cx=int(native.count_ops().get('cx',0)),rotations=int(native.count_ops().get('rz',0)),
                     native_depth=native.depth(),native_state_error=ne,logical_state_error=e,optimization_level=selected_level,
                     max_phase_error_rad=float(max(abs(pred-goal))),zero_phase_error=float(abs(pred[0])),
                     logical_basis_checks=1<<w,uniform_state_fidelity=float(abs(np.mean(np.exp(1j*(pred-goal))))**2),
                     grouped_parity_echo=True,ancillas=0,total_qubits=w,measurements=0,no_postselection=True)
            print(json.dumps(row),flush=True);configs.append(row)
    best=min(configs,key=lambda a:(a['native_cx']+a['rotations'],a['native_depth']))
    print(json.dumps(dict(audit='ISR_hybrid_selected',width=w,alpha=alpha,tolerance=tol,best=best)),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--width',type=int,required=True);a=p.parse_args()
    for alpha in (1.,math.pi):
        for tol in (.02,.001):audit(a.width,alpha,tol)
