"""ISR: bounded-workspace coherent prefix phase with checkpointed flags.
Compare the previous fully nested flag circuit to ancilla-free direct
multi-control phases, capped nesting, and multi-bit flag checkpoints.
All variants implement the identical pointwise phase approximation.
"""
import argparse,math,json,inspect
import numpy as np
from qrr_isr_prefix_recycle import plan,leaves,approx,build as full_build

def bounded(t,w,cap,mode):
    from qiskit import QuantumCircuit
    from qiskit.circuit.library import RCCXGate
    cap=min(cap,w-1)
    q=QuantumCircuit(w+cap)
    def phase(angle,ctrl):
        if abs(angle)<1e-15:return
        if not ctrl:q.global_phase+=angle
        elif len(ctrl)==1:q.p(angle,ctrl[0])
        else:q.mcp(angle,ctrl[:-1],ctrl[-1])
    def at_leaf(t,ctrl):
        _,lo,s,a,b,e=t
        phase(a,ctrl)
        if b:
            for i in range(s):phase(b*(1<<i),ctrl+[i])
    def direct(t,ctrl):
        if t[0]=='leaf':at_leaf(t,ctrl);return
        _,_,s,l,h=t;b=s-1
        direct(h,ctrl+[b]);q.x(b);direct(l,ctrl+[b]);q.x(b)
    def nested(t,flag,used):
        if t[0]=='leaf':at_leaf(t,[flag]);return
        if used>=cap:direct(t,[flag]);return
        _,_,s,l,h=t;bit=s-1;aux=w+used
        triple=[flag,bit,aux]
        q.append(RCCXGate(),triple);nested(h,aux,used+1)
        q.cx(flag,aux);nested(l,aux,used+1);q.cx(flag,aux)
        q.append(RCCXGate().inverse(),triple)
    def frontier(t,limit,path=()):
        if not limit or t[0]=='leaf':return [(t,path)]
        _,_,s,l,h=t;bit=s-1
        return frontier(h,limit-1,path+((bit,1),))+frontier(l,limit-1,path+((bit,0),))
    def chunk(t,flag,used):
        if t[0]=='leaf':at_leaf(t,[flag]);return
        if used>=cap:direct(t,[flag]);return
        remaining=t[2]
        stride=max(1,math.ceil(remaining/(cap-used)))
        if stride==1:
            _,_,s,l,h=t;bit=s-1;aux=w+used;triple=[flag,bit,aux]
            q.append(RCCXGate(),triple);chunk(h,aux,used+1)
            q.cx(flag,aux);chunk(l,aux,used+1);q.cx(flag,aux)
            q.append(RCCXGate().inverse(),triple);return
        for node,path in frontier(t,stride):
            for bit,v in path:
                if not v:q.x(bit)
            ctrl=[flag]+[bit for bit,_ in path];aux=w+used
            if len(ctrl)==2:
                triple=ctrl+[aux];q.append(RCCXGate(),triple)
                chunk(node,aux,used+1);q.append(RCCXGate().inverse(),triple)
            else:
                q.mcx(ctrl,aux);chunk(node,aux,used+1);q.mcx(ctrl,aux)
            for bit,v in reversed(path):
                if not v:q.x(bit)
    if t[0]=='leaf':at_leaf(t,[])
    else:
        _,_,s,l,h=t;bit=s-1
        visit=chunk if mode=='chunk' else nested
        visit(h,bit,0);q.x(bit);visit(l,bit,0);q.x(bit)
    return q

def verify(q,w,pred):
    from qiskit.circuit.library import MCXGate,MCPhaseGate
    xs=np.arange(1<<w,dtype=np.int64);state=xs.copy()
    amp=np.full(len(xs),np.exp(1j*float(q.global_phase)),dtype=complex)
    for ins in q.data:
        wires=[q.find_bit(a).index for a in ins.qubits];op=ins.operation
        if isinstance(op,MCXGate) or op.name in ('mcx','mcx_gray','mcx_recursive','mcx_vchain'):
            mask=sum(1<<b for b in wires[:-1]);state^=((state&mask)==mask).astype(np.int64)<<wires[-1]
            continue
        if isinstance(op,MCPhaseGate) or op.name in ('mcphase','mcp'):
            mask=sum(1<<b for b in wires);amp*=np.exp(1j*float(op.params[0])*((state&mask)==mask));continue
        ix=np.zeros(len(xs),dtype=np.int64)
        for j,b in enumerate(wires):ix|=((state>>b)&1)<<j
        m=np.asarray(op.to_matrix());dst=np.argmax(abs(m),axis=0);val=m[dst,np.arange(len(dst))]
        assert np.max(abs(abs(val)-1))<1e-10
        amp*=val[ix]
        for j,b in enumerate(wires):state=(state&~(1<<b))|(((dst[ix]>>j)&1)<<b)
    assert np.array_equal(state,xs)
    e=float(max(abs(amp-np.exp(1j*pred))));assert e<1e-7,e
    return e

def exact_parity_expansion(q):
    """Fallback fixed analytic phase synthesis; no small-angle pruning.
    Each positive multi-controlled phase is expanded via its exact Walsh
    coefficients; Gray-order parity sharing avoids repeated compute/uncompute.
    """
    from qiskit import QuantumCircuit
    from qiskit.circuit.library import MCPhaseGate
    out=QuantumCircuit(q.num_qubits);out.global_phase=q.global_phase
    for ins in q.data:
        wires=[q.find_bit(a).index for a in ins.qubits];op=ins.operation
        if not isinstance(op,MCPhaseGate) and op.name not in ('mcphase','mcp'):
            out.append(op,wires);continue
        theta=float(op.params[0]);k=len(wires);base=theta/(1<<k)
        out.global_phase+=base
        for pivot in range(k):
            current=0
            for i in range(1<<pivot):
                mask=i^(i>>1);delta=current^mask
                for b in range(pivot):
                    if delta>>b&1:out.cx(wires[b],wires[pivot])
                c=base*(-1 if (mask.bit_count()+1)%2 else 1)
                out.rz(-2*c,wires[pivot]);current=mask
            for b in range(pivot):
                if current>>b&1:out.cx(wires[b],wires[pivot])
    return out

def audit(w,alpha,tol):
    from qiskit import transpile,QuantumCircuit
    from qiskit.quantum_info import Statevector
    t=plan(w,alpha,tol,True);goal,pred=approx(t,w,alpha,tol)
    configs=[('full',w-1),('nested',2),('nested',4),('chunk',2),('chunk',4)]
    if w<=10:configs=[('nested',0),('nested',1)]+configs
    for mode,cap in configs:
        if cap>w-1:continue
        q=full_build(t,w,True) if mode=='full' else bounded(t,w,cap,mode)
        err=verify(q,w,pred)
        # A diagonal operator is applied to arbitrary superpositions. The
        # transpiler must not assume data wires that are first used later
        # are |0> scratch. That caused the first chunked native audit to fail.
        kw=dict(basis_gates=['cx','rz','sx','x'],optimization_level=3,
                seed_transpiler=2065,approximation_degree=1.)
        if 'qubits_initially_zero' in inspect.signature(transpile).parameters:
            kw['qubits_initially_zero']=False
        def native_check(c):
            if q.num_qubits>16 or w>10:return None
            assert c.num_qubits==q.num_qubits
            u=QuantumCircuit(q.num_qubits);u.h(range(w));u.compose(c,inplace=True)
            v=Statevector.from_instruction(u).data*np.sqrt(1<<w)
            v*=np.exp(-1j*np.angle(v[0]))
            return float(max(np.max(abs(v[:1<<w]-np.exp(1j*pred))),np.max(abs(v[1<<w:]),initial=0)))
        # Explicit multi-control definitions provide a conservative alternate
        # when high-level synthesis produces an invalid native operator.
        lowering='arbitrary_input_transpile'
        src=q if 'qubits_initially_zero' in kw else q.decompose(gates_to_decompose=['mcx','mcphase'],reps=5)
        native=transpile(src,**kw);ne=native_check(native)
        if ne is not None and ne>=1e-7:
            src=q.decompose(gates_to_decompose=['mcx','mcphase'],reps=5)
            for level in (3,1,0):
                lowering='explicit_multicontrol_definition_opt'+str(level)
                native=transpile(src,**dict(kw,optimization_level=level));ne=native_check(native)
                if ne<1e-7:break
        if ne is not None and ne>=1e-7:
            lowering='exact_walsh_expansion_opt0'
            src=exact_parity_expansion(q)
            native=transpile(src,**dict(kw,optimization_level=0));ne=native_check(native)
        assert ne is None or ne<1e-7,('native_validation_failed',mode,cap,ne)
        print(json.dumps(dict(audit='ISR_bounded_recycle',width=w,alpha=alpha,tolerance=tol,mode=mode,ancilla_budget=cap,
            ancillas=q.num_qubits-w,total_qubits=q.num_qubits,leaves=len(leaves(t)),max_phase_error_rad=float(max(abs(goal-pred))),
            logical_phase_error=err,logical_basis_checks=1<<w,native_state_error=ne,
            uniform_state_fidelity=float(abs(np.mean(np.exp(1j*(goal-pred))))**2),
            native_cx=int(native.count_ops().get('cx',0)),rotations=int(native.count_ops().get('rz',0)),
            native_depth=native.depth(),native_lowering=lowering,native_superposition_verified=ne is not None,scratch_clean=True,measurements=0,no_postselection=True)),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--width',type=int,required=True);a=p.parse_args()
    for alpha in (1.,math.pi):
        for tol in (.02,.001):audit(a.width,alpha,tol)
