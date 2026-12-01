"""Optional exact Cython proof backend; never silently downgrade a requested backend."""
from array import array
from pathlib import Path

OP = {'X':1,'CX':2,'CCX':3,'SWAP':4,'CSWAP':5,'Z':6,'CZ':6,'CCZ':6,
      'S':6,'S_DAG':6,'T':6,'T_DAG':6,'Z_POW':7}
MASK = (1 << 64) - 1
_kernel = None

def _load():
    global _kernel
    if _kernel is None:
        import pyximport
        pyximport.install(language_level=3, build_dir=str(Path.home()/'.cache'/'qrr-cython-benchmark'))
        from competition.optimizer.research import qrr_cython_kernel
        _kernel = qrr_cython_kernel
    return _kernel

def signature(gates, wires):
    from competition.optimizer.autonomous import core
    if len(wires)>10:
        raise ValueError('exact table width exceeds 10')
    ix={q:i for i,q in enumerate(wires)}
    ops, qa, qb, qc=(array('i') for _ in range(4))
    hi,lo=array('Q'),array('Q')
    for gate in gates:
        if gate.op not in OP:
            raise ValueError('unsupported proof operation: '+gate.op)
        q=[ix[x] for x in gate.q]
        q += [-1]*(3-len(q))
        ops.append(OP[gate.op]);qa.append(q[0]);qb.append(q[1]);qc.append(q[2])
        ticks=(core.phase_ticks(gate) if gate.op in core.PHASE or gate.op=='Z_POW' else 0)%core.TURN
        hi.append(ticks>>64);lo.append(ticks&MASK)
    return _load().signature(ops,qa,qb,qc,hi,lo,len(wires))
