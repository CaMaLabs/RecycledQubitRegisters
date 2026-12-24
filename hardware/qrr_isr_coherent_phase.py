"""Coherent inverse-square-root phase map on positive integer basis states.
U|x> = exp(i*alpha/sqrt(x))|x>, with x=0 mapped to identity.
Compares bounded-error dyadic prefix/subset circuits against Walsh parity circuits.
No measurement, factor search, or factor-specific conditioning.
"""
import argparse,json,math
import numpy as np
from qiskit import QuantumCircuit,transpile
from qiskit.quantum_info import Statevector

def walsh(values):
    a=values.copy();n=len(a);h=1
    while h<n:
        for k in range(0,n,2*h):
            u=a[k:k+h].copy();v=a[k+h:k+2*h].copy()
            a[k:k+h]=u+v;a[k+h:k+2*h]=u-v
        h*=2
    return a/n

def parity_circuit(target,w,tol):
    coeff=walsh(target)
    pred=np.full(len(target),coeff[0])
    qc=QuantumCircuit(w);qc.global_phase=float(coeff[0])
    order=sorted(range(1,len(target)),key=lambda i:abs(coeff[i]),reverse=True)
    terms=0
    for mask in order:
        if np.max(abs(pred-pred[0]-target))<=tol:break
        c=float(coeff[mask])
        if abs(c)<1e-15:continue
        bits=[i for i in range(w) if mask>>i&1]
        dst=bits[-1]
        for i in bits[:-1]:qc.cx(i,dst)
        qc.rz(-2*c,dst)
        for i in reversed(bits[:-1]):qc.cx(i,dst)
        pred+=c*np.array([1-2*((mask&x).bit_count()%2) for x in range(len(target))])
        terms+=1
    qc.global_phase-=float(pred[0])
    pred-=pred[0]
    assert np.max(abs(pred-target))<=tol+1e-12
    return qc,pred,terms

def prefix_plan(target,w,tol):
    # Dynamic programming over dyadic boundaries. Each leaf can be a constant
    # phase or affine phase on the remaining low bits. Cost is a proxy, not
    # a proof of minimum transpiled CX count.
    def cost(p,s,a,b):
        return ((p+1)**2 if abs(a)>1e-15 else 0)+((p+2)**2*s if abs(b)>1e-15 else 0)
    def node(lo,s):
        size=1<<s;p=w-s;y=target[lo:lo+size];x=np.arange(size)
        options=[]
        for b in (0.,float((y[-1]-y[0])/(size-1)) if size>1 else 0.):
            diff=y-b*x
            a=float((diff.min()+diff.max())/2)
            if lo==0 and abs(a)>1e-14:continue
            if np.max(abs(a+b*x-y))<=tol+1e-13:
                options.append((cost(p,s,a,b),[(lo,s,a,b)]))
        if s:
            c1,l1=node(lo,s-1);c2,l2=node(lo+(1<<(s-1)),s-1)
            options.append((c1+c2,l1+l2))
        return min(options,key=lambda z:(z[0],len(z[1])))
    return node(0,w)[1]

def prefix_circuit(target,w,tol):
    leaves=prefix_plan(target,w,tol)
    qc=QuantumCircuit(w);pred=np.zeros(len(target));terms=0
    for lo,s,a,b in leaves:
        prefix=list(range(s,w));zeros=[i for i in prefix if not(lo>>i&1)]
        for i in zeros:qc.x(i)
        def phase(theta,controls,dst=None):
            nonlocal terms
            if abs(theta)<1e-15:return
            if dst is None:
                if not controls:qc.global_phase+=theta;return
                controls,dst=controls[:-1],controls[-1]
            if controls:qc.mcp(theta,controls,dst)
            else:qc.p(theta,dst)
            terms+=1
        phase(a,prefix)
        for j in range(s):phase(b*(1<<j),prefix,j)
        for i in reversed(zeros):qc.x(i)
        pred[lo:lo+(1<<s)]=a+b*np.arange(1<<s)
    assert abs(pred[0])<1e-13
    assert np.max(abs(pred-target))<=tol+1e-12
    return qc,pred,terms,len(leaves)

def audit(w,alpha,tol):
    x=np.arange(1<<w);target=np.zeros(len(x));target[1:]=alpha/np.sqrt(x[1:])
    candidates=[]
    a,b,c=parity_circuit(target,w,tol);candidates.append(('walsh_truncated',a,b,c,None))
    a,b,c,d=prefix_circuit(target,w,tol);candidates.append(('dyadic_subset_affine',a,b,c,d))
    a,b,c=parity_circuit(target,w,1e-12);candidates.append(('walsh_exact',a,b,c,None))
    for mode,qc,pred,terms,leaves in candidates:
        def amplitudes(circuit):
            test=QuantumCircuit(w);test.h(range(w));test.compose(circuit,inplace=True)
            return Statevector.from_instruction(test).data*np.sqrt(1<<w)
        expected=np.exp(1j*pred)
        raw=amplitudes(qc)
        logical_error=float(np.max(abs(raw-expected)))
        assert logical_error<1e-7, (mode,w,alpha,tol,'logical',logical_error)
        # Compare relative phase with x=0 as the reference; report any
        # global offset separately. Never relax the relative error bound.
        for level in (3,1,0):
            native=transpile(qc,basis_gates=['rz','sx','x','cx'],optimization_level=level,
                             approximation_degree=1.0,seed_transpiler=2057)
            raw=amplitudes(native)
            offset=float(np.angle(raw[0]))
            actual=raw*np.exp(-1j*offset)
            native_error=float(np.max(abs(actual-expected)))
            print(json.dumps(dict(audit='ISR_compile_check',width=w,alpha=alpha,tolerance=tol,
                mode=mode,optimization_level=level,logical_error=logical_error,
                native_relative_error=native_error,global_phase_offset_rad=offset,
                passed=native_error<1e-7)),flush=True)
            if native_error<1e-7:break
        assert native_error<1e-7, (mode,w,alpha,tol,'native',native_error)
        phase_error=float(np.max(abs(np.angle(actual*np.exp(-1j*target)))))
        assert phase_error<=tol+1e-7
        fidelity=float(abs(np.vdot(np.exp(1j*target),actual)/len(target))**2)
        print(json.dumps(dict(audit='ISR_coherent_phase',width=w,alpha=alpha,tolerance=tol,
            mode=mode,terms=terms,leaves=leaves,max_phase_error_rad=phase_error,
            zero_phase_error=float(abs(np.angle(actual[0]))),uniform_state_fidelity=fidelity,
            circuit_unitary=True,measurement_count=0,ancillas=0,logical_depth=qc.depth(),
            optimization_level=level,native_relative_error=native_error,global_phase_offset_rad=offset,
            native_depth=native.depth(),native_cx=int(native.count_ops().get('cx',0)),
            native_ops=dict(native.count_ops()),input_zero_policy='identity_target')),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--width',type=int,choices=[4,6,8],required=True)
    args=p.parse_args()
    for alpha in (1.,math.pi):
        for tol in (.02,.005,.001):
            audit(args.width,alpha,tol)
