#!/usr/bin/env python3
"""Same-circuit conditional measurement: observe q=5, infer p=7 given pq=35.

Prepare (1/4) sum_{p,q in {1,3,5,7}} |p>|q>|p*q>, using actual
reversible multiplication and NO planted factor values in the arithmetic.
Sequentially measure:
  1. product register Y (condition on Y=35)
  2. factor Q (condition on Q=5), while P is UNMEASURED
  3. factor P, which must read 7 in that branch

Both criteria are HERALDED in the circuit with dynamic classical feedback,
as well as audited in postprocessing. A control reports q=5 without
conditioning on Y=35, demonstrating that measuring Q alone does not
determine P. This demonstrates projection, NOT quantum speedup.
"""
import argparse,json
from qiskit import QuantumCircuit,QuantumRegister,ClassicalRegister,transpile
from qiskit_aer import AerSimulator
from qrr_carry_conditioned_scaling_n143_n209 import ops_for,apply_mult

N=35
KNOWN_Q=5
P_WIDTH=Q_WIDTH=3
CAND_WIDTH=4
PRODUCT_WIDTH=6

def circuit():
    cand=QuantumRegister(CAND_WIDTH,"factors")
    prod=QuantumRegister(PRODUCT_WIDTH,"product")
    herald=QuantumRegister(2,"herald")
    y=ClassicalRegister(PRODUCT_WIDTH,"y_measured")
    q=ClassicalRegister(Q_WIDTH-1,"q_measured")
    projected=ClassicalRegister(1,"product_35")
    known=ClassicalRegister(1,"q_is_5")
    p=ClassicalRegister(P_WIDTH-1,"p_measured")
    qc=QuantumCircuit(cand,prod,herald,y,q,projected,known,p)
    qc.h(cand)
    apply_mult(qc,cand,prod,ops_for(P_WIDTH,Q_WIDTH,PRODUCT_WIDTH))
    qc.barrier()
    qc.measure(prod,y)
    # Trigger the N=35 marker from the already-measured product register.
    with qc.if_test((y,N)):
        qc.x(herald[0])
    qc.measure(herald[0],projected[0])
    qc.barrier()
    # Measure q=5 (encoded as q = 1+2c+4d; c=0,d=1).
    # p is still unmeasured here.
    qc.measure(cand[2:],q)
    with qc.if_test((q,(KNOWN_Q-1)//2)):
        qc.x(herald[1])
    qc.measure(herald[1],known[0])
    qc.barrier()
    qc.measure(cand[:2],p)
    return qc

def analyze(counts,shots):
    total=0;prod35=0;q5=0;both=0;p_when_both={};p_when_q5={}
    inconsistent=0
    for key,num in counts.items():
        parts=key.split()
        # Qiskit prints newest creg first: p,known,projected,q,y
        if len(parts)!=5:raise ValueError(("register layout",key,parts))
        pbits,qflag,yflag,qbits,ybits=parts
        p=1+2*int(pbits,2);q=1+2*int(qbits,2)
        measured_y=int(ybits,2)
        qty=int(num)
        total+=qty
        is_product=measured_y==N
        is_q=q==KNOWN_Q
        if measured_y!=p*q or int(yflag)!=int(is_product) or int(qflag)!=int(is_q):
            inconsistent+=qty
        if is_product:prod35+=qty
        if is_q:
            q5+=qty
            p_when_q5[str(p)]=p_when_q5.get(str(p),0)+qty
        if is_product and is_q:
            both+=qty
            p_when_both[str(p)]=p_when_both.get(str(p),0)+qty
    assert total==shots
    assert inconsistent==0,(inconsistent,p_when_both)
    assert both>0
    assert p_when_both=={"7":both},p_when_both
    assert len(p_when_q5)>1,p_when_q5
    return dict(event="conditional_factor_register_projection",N=N,
       shots=shots,measured_q=KNOWN_Q,
       product_constraint_shots=prod35,q5_shots=q5,
       joint_condition_shots=both,
       joint_condition_rate=both/shots,
       theory_joint_condition_probability=1/16,
       p_distribution_given_q5_only=p_when_q5,
       p_distribution_given_product35_and_q5=p_when_both,
       p_unmeasured_when_q_was_measured=True,
       classical_feedback_inside_circuit=True,
       observed_p_is_7_in_every_accepted_shot=True,
       shot_consistency_errors=inconsistent,
       q5_only_does_not_determine_p=True,
       quantum_speedup_claimed=False,real_qpu=False)

def main():
    a=argparse.ArgumentParser()
    a.add_argument("--shots",type=int,default=4096)
    a.add_argument("--resources-only",action="store_true")
    args=a.parse_args()
    if not 128<=args.shots<=32768:raise ValueError("shots must be 128..32768")
    qc=circuit()
    print(json.dumps(dict(event="resource_summary",
       qubits=qc.num_qubits,classical_bits=qc.num_clbits,
       logical_depth=qc.depth(),operations=dict(qc.count_ops()),
       measurement_sequence=["product","q","p"],
       product_conditions_via_classical_feedback=True)),flush=True)
    if args.resources_only:return
    sim=AerSimulator(seed_simulator=350507,method="matrix_product_state")
    result=sim.run(transpile(qc,sim,optimization_level=1),shots=args.shots).result()
    print(json.dumps(analyze(result.get_counts(),args.shots),sort_keys=True),flush=True)

if __name__=="__main__":main()
