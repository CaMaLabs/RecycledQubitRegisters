"""Non-enumerative reversible carry-lift arithmetic resource audit.

Given an odd p and public N, construct q=N/p mod 2**w by sequential
low-bit carry lifting; accumulate exact p*q. Prefix circuits truncate
the accumulator at w+end bits. No candidate enumeration, ANF/BDD/lookup
table, factor identity, or solution count enters synthesis.
Toy exhaustive checks and sampled larger checks are validation only.
Gate counts are logical component estimates, not attack viability.
"""
import argparse, json, math, random, time
from qiskit import QuantumCircuit, transpile
from qiskit.circuit.library import CDKMRippleCarryAdder
import numpy as np
def emit(**x):print(json.dumps(x,default=str),flush=True)
def registers(w,end):
    L=w+end
    p=list(range(w));q=list(range(w,2*w));a=list(range(2*w,2*w+L))
    scratch=list(range(2*w+L,2*w+2*L));helper=2*w+2*L
    return p,q,a,scratch,helper,helper+1
def controlled_add(w,j,p,q,a,scratch,helper):
    # Controlled shifted p addition using a clean temporary addend.
    # CDKM fixed-width adder implements modular addition on its target.
    m=len(a)-j;z=QuantumCircuit(helper+1)
    for k in range(min(w,m)):z.ccx(q[j],p[k],scratch[k])
    z.append(CDKMRippleCarryAdder(m,kind="fixed"),scratch[:m]+a[j:]+[helper])
    for k in reversed(range(min(w,m))):z.ccx(q[j],p[k],scratch[k])
    return z
def lift(w,N,end):
    p,q,a,scratch,helper,n=registers(w,end);z=QuantumCircuit(n)
    z.x(q[0])
    for k in range(w):z.cx(p[k],a[k])
    adds=[]
    for j in range(1,w):
        z.cx(a[j],q[j])
        if (N>>j)&1:z.x(q[j])
        add=controlled_add(w,j,p,q,a,scratch,helper);z.compose(add,inplace=True);adds.append(add)
    return z,adds,(p,q,a,scratch,helper,n)
def phase_oracle(w,N,end,angle=math.pi):
    assert end>=1
    U,_,(p,q,a,scratch,helper,n)=lift(w,N,end)
    z=U.copy();bits=a[w:w+end]
    neg=[b for j,b in enumerate(bits,w) if not(N>>j&1)]
    if neg:z.x(neg)
    if len(bits)==1:z.p(angle,bits[0])
    else:
        # AND chain into scratch, clean because every addition uncomputed it.
        z.ccx(bits[0],bits[1],scratch[0])
        for j in range(2,len(bits)):z.ccx(scratch[j-2],bits[j],scratch[j-1])
        z.p(angle,scratch[len(bits)-2])
        for j in reversed(range(2,len(bits))):z.ccx(scratch[j-2],bits[j],scratch[j-1])
        z.ccx(bits[0],bits[1],scratch[0])
    if neg:z.x(neg)
    z.compose(U.inverse(),inplace=True)
    return z
def clean_readout(w,N):
    U,adds,(p,q,a,scratch,helper,n)=lift(w,N,0);z=U.copy()
    # Erase only product accumulator, not the computed quotient.
    for add in reversed(adds):z.compose(add.inverse(),inplace=True)
    for j in reversed(range(w)):z.cx(p[j],a[j])
    return z
BASIS=["x","cx","ccx","p","h"]
def compiled(q):
    return transpile(q,basis_gates=BASIS,optimization_level=0,seed_transpiler=2065,approximation_degree=1.)
def counts(q):
    t=compiled(q);o=t.count_ops()
    return dict(qubits=t.num_qubits,depth=t.depth(),x=int(o.get("x",0)),cx=int(o.get("cx",0)),
                ccx=int(o.get("ccx",0)),p=int(o.get("p",0)),h=int(o.get("h",0)),other={k:int(v) for k,v in o.items() if k not in BASIS},
                cx_6_per_toffoli=int(o.get("cx",0))+6*int(o.get("ccx",0)))
def bitops(q):
    t=compiled(q);ops=[]
    for ins in t.data:
        k=ins.operation.name;ids=[t.find_bit(b).index for b in ins.qubits]
        assert k in ("x","cx","ccx","p"),k
        ops.append((k,ids,float(ins.operation.params[0]) if k=="p" else 0.))
    return ops
def eval_ops(ops,z):
    angle=0.
    for k,b,a in ops:
        if k=="p":
            if z>>b[0]&1:angle+=a
        elif k=="x" or all(z>>c&1 for c in b[:-1]):z^=1<<b[-1]
    return z,angle
def verify(w,N,end,vals):
    U,_,(p,q,a,scratch,helper,n)=lift(w,N,end)
    ops=bitops(U);O=bitops(phase_oracle(w,N,end,math.pi/3)) if end else None
    for x in vals:
        y=N*pow(x,-1,1<<w)%(1<<w)
        z,f=eval_ops(ops,x)
        expected=x|(y<<w)|((x*y% (1<<(w+end)))<<(2*w))
        assert z==expected and abs(f)<1e-10,(w,N,end,x,z,expected)
        if O:
            out,ang=eval_ops(O,x)
            hit=((x*y)^N)&((1<<(w+end))-1)==0
            assert out==x and abs(ang-(math.pi/3 if hit else 0.))<1e-9,(w,end,x,hit,ang)
    return len(vals)
def readout_verify(w,N,vals):
    ops=bitops(clean_readout(w,N))
    for x in vals:
        z,f=eval_ops(ops,x);y=N*pow(x,-1,1<<w)%(1<<w)
        assert z==x|(y<<w) and abs(f)<1e-10
    return len(vals)
def stage_rounds(prob):
    if prob>=1-1e-13:return 0
    return max(1,math.ceil(math.pi/(4*math.asin(math.sqrt(prob)))-.5-1e-12))
def toy_comparison(w,N,resource,read):
    # Independent validation uses exhaustive small-domain counts only AFTER
    # all arithmetic resource circuits are constructed; these counts are
    # calibration advice, not part of the scalable synthesis claim.
    domain=range((1<<(w-1))+1,1<<w,2)
    cnt={j:0 for j in range(w+1)}
    for x in domain:
        y=N*pow(x,-1,1<<w)%(1<<w);P=x*y
        for j in cnt:cnt[j]+=int(((P^N)&((1<<(w+j))-1))==0)
    assert cnt[w]==2
    # Exact-phase rotation rounds count (not measured recovery); a global
    # rank reflection needs a phase AND chain on w-2 free controls.
    R=max(0,2*(w-3));reflect_cx=6*R
    def cost(j):return resource[j]["cx_6_per_toffoli"]
    G=stage_rounds(cnt[w]/cnt[0]);g=G*(cost(w)+reflect_cx)+read["cx_6_per_toffoli"]
    paths=[]
    for seq in ((w,), (w//2,w), (w//3,2*w//3,w)):
        prev=0;A=0;rounds=0
        for j in seq:
            k=stage_rounds(cnt[j]/cnt[prev]);A=(2*k+1)*A+k*(cost(j)+reflect_cx)
            rounds+=k;prev=j
        paths.append(dict(schedule=seq,rounds=rounds,recursive_cx_proxy=A+read["cx_6_per_toffoli"]))
    return dict(counts=cnt,ordinary_grover_rounds=G,ordinary_cx_proxy=g,recursive=paths,
                calibration_uses_domain_counts=True,not_full_resource_model=True)
def main(w,N):
    t=time.monotonic();rng=random.Random(1729+w)
    vals=list(range(1,1<<w,2)) if w<=8 else [1,(1<<w)-1,(1<<(w-1))+1]+[rng.randrange(1,1<<w,2) for _ in range(32 if w<=16 else 8)]
    # Width sweep uses fixed publicly known odd constants at larger widths;
    # only toy known semiprimes receive search-count calibration.
    ends=sorted(set([1,w//3,w//2,2*w//3,w]))
    resource={}
    for end in ends:
        b=time.monotonic();q=phase_oracle(w,N,end)
        co=counts(q);chk=verify(w,N,end,vals)
        resource[end]=co
        emit(kind="arith_oracle",width=w,N=N,prefix=end,verified_basis_inputs=chk,resources=co,
             lookup_entries=0,synthesis_and_verification_seconds=time.monotonic()-b)
    q=clean_readout(w,N);read=counts(q);chk=readout_verify(w,N,vals)
    emit(kind="arith_readout",width=w,N=N,verified_basis_inputs=chk,resources=read,lookup_entries=0)
    if w<=10:emit(kind="toy_search_comparison",width=w,N=N,**toy_comparison(w,N,resource,read))
    emit(kind="summary",width=w,N=N,elapsed=time.monotonic()-t,lookup_entries=0)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--width",type=int,required=True);p.add_argument("--N",type=int,required=True);a=p.parse_args();main(a.width,a.N)
