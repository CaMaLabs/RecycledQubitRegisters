"""Shared parity networks for generic inverse-square-root phase maps.

Each group shares a pivot; CNOTs update its parity label rather than
uncomputing every term. The parity label is restored at the group boundary.
Exact diagonal synthesis is included as a strong reference. No ancillas.
"""
import argparse,json,math
import numpy as np
from qiskit import QuantumCircuit,transpile
from qiskit.quantum_info import Statevector
from qrr_isr_coherent_phase import walsh,prefix_plan

def gray_index(g):
    n=0
    while g:
        n^=g;g>>=1
    return n

def length(route):
    return sum((a^b).bit_count() for a,b in zip([0]+route,route+[0]))

def route_masks(masks,w):
    masks=list(masks)
    if not masks:return []
    orders=[sorted(masks,key=gray_index)]
    # Also consider reversed bit significance and nearest-neighbor routing.
    def reverse(m):
        return sum(((m>>i)&1)<<(w-1-i) for i in range(w))
    orders.append(sorted(masks,key=lambda m:gray_index(reverse(m))))
    left=set(masks);m=0;greedy=[]
    while left:
        m=min(left,key=lambda x:((m^x).bit_count(),x))
        greedy.append(m);left.remove(m)
    orders.append(greedy)
    return min(orders,key=length)

def group_plan(coeff,w):
    masks=[m for m in range(1,len(coeff)) if abs(coeff[m])>1e-14]
    candidates=[]
    # Group by highest or lowest occupied bit, and alternatively by a
    # frequency-ranked order. Any pivot appearing in the parity is valid.
    freq=[sum(bool(m&(1<<i)) for m in masks) for i in range(w)]
    for order in (list(range(w)),list(reversed(range(w))),
                  sorted(range(w),key=lambda i:(freq[i],i))):
        groups={i:[] for i in order}
        for m in masks:
            pivot=next(i for i in order if m&(1<<i))
            groups[pivot].append(m^(1<<pivot))
        routes=[(p,route_masks(g,w)) for p,g in groups.items() if g]
        candidates.append((sum(length(r) for p,r in routes),routes))
    return min(candidates,key=lambda x:x[0])

def synth(coeff,w,shared):
    qc=QuantumCircuit(w);qc.global_phase=float(coeff[0])
    if shared:
        cost,routes=group_plan(coeff,w)
        for p,route in routes:
            current=0
            for m in route:
                delta=current^m
                for i in range(w):
                    if delta>>i&1:qc.cx(i,p)
                qc.rz(float(-2*coeff[m|(1<<p)]),p)
                current=m
            for i in range(w):
                if current>>i&1:qc.cx(i,p)
        assert qc.count_ops().get('cx',0)==cost
    else:
        for m in range(1,len(coeff)):
            if abs(coeff[m])<=1e-14:continue
            bits=[i for i in range(w) if m>>i&1];p=bits[-1]
            for i in bits[:-1]:qc.cx(i,p)
            qc.rz(float(-2*coeff[m]),p)
            for i in reversed(bits[:-1]):qc.cx(i,p)
    return qc

def truncate(coeff,tol,target):
    # Add coefficients by magnitude until the pointwise relative phase
    # guarantee is met, including the x=0 phase reference.
    x=np.arange(len(target));out=np.zeros_like(coeff)
    pred=np.zeros_like(target)
    # Compute parity columns from integer bit counts, then update in place.
    for m in sorted(range(1,len(coeff)),key=lambda m:abs(coeff[m]),reverse=True):
        if np.max(abs(pred-target))<=tol:break
        c=coeff[m];out[m]=c
        pred+=c*(np.array([1-2*((m&int(i)).bit_count()%2) for i in x])-1)
    out[0]=-sum(out[1:])
    assert np.max(abs(pred-target))<=tol+1e-12
    return out,pred

def measure(qc,pred,target,w):
    expected=np.exp(1j*pred)
    def amp(c):
        q=QuantumCircuit(w);q.h(range(w));q.compose(c,inplace=True)
        return Statevector.from_instruction(q).data*np.sqrt(1<<w)
    raw=amp(qc);error=float(np.max(abs(raw-expected)))
    assert error<1e-7,('logical',error)
    # Native CX/RZ synthesis needs no lowering. Compare only exact-enough
    # optimized circuits, keeping unoptimized native output as a fallback.
    best=qc;best_level=0;actual=raw;besterr=error
    for level in (1,3):
        c=transpile(qc,basis_gates=['cx','rz','sx','x'],optimization_level=level,
                    seed_transpiler=2065,approximation_degree=1.0)
        v=amp(c);v*=np.exp(-1j*np.angle(v[0]))
        e=float(np.max(abs(v-expected)))
        if e<1e-7 and (c.count_ops().get('cx',0),c.depth())<(best.count_ops().get('cx',0),best.depth()):
            best,best_level,actual,besterr=c,level,v,e
    phase_error=float(np.max(abs(np.angle(actual*np.exp(-1j*target)))))
    return dict(phase_error_rad=phase_error,logical_state_error=error,native_state_error=besterr,
        uniform_state_fidelity=float(abs(np.vdot(np.exp(1j*target),actual)/len(target))**2),
        raw_cx=int(qc.count_ops().get('cx',0)),native_cx=int(best.count_ops().get('cx',0)),
        native_depth=best.depth(),rotations=int(best.count_ops().get('rz',0)),
        optimization_level=best_level,ancillas=0,measurements=0)

def audit(w,alpha,tol):
    target=np.zeros(1<<w);target[1:]=alpha/np.sqrt(np.arange(1,1<<w))
    coeff=walsh(target);trunc,pred=truncate(coeff,tol,target)
    approx=np.zeros_like(target)
    for lo,s,a,b in prefix_plan(target,w,tol):
        approx[lo:lo+(1<<s)]=a+b*np.arange(1<<s)
    # Keep all nonzero Walsh coefficients of the dyadic approximation.
    # Shared parity synthesis avoids separately decomposing each prefix gate.
    dyadic=walsh(approx)
    for name,c,v,shared in [('independent_truncated',trunc,pred,False),
          ('shared_truncated',trunc,pred,True),('shared_exact',coeff,target,True),
          ('shared_dyadic',dyadic,approx,True)]:
        q=synth(c,w,shared);result=measure(q,v,target,w)
        assert result['phase_error_rad']<=tol+1e-7
        print(json.dumps(dict(audit='ISR_shared_parity',width=w,alpha=alpha,tolerance=tol,
            mode=name,terms=int(np.count_nonzero(abs(c[1:])>1e-14)),**result)),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--width',type=int,choices=[4,6,8,10],required=True)
    a=p.parse_args()
    for alpha in (1.,math.pi):
        for tol in (.02,.005,.001):audit(a.width,alpha,tol)
