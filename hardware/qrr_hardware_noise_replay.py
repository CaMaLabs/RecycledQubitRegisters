"""Replay the immutable, physically submitted QPY circuits under calibrated Aer noise.
Read-only IBM calibration access; this script has no Runtime submission path.
"""
import argparse,hashlib,json,math,os
from datetime import datetime,timezone
from pathlib import Path
from collections import Counter
import numpy as np
from qiskit import qpy
from qiskit.quantum_info import Statevector
from qiskit_aer import AerSimulator
from qiskit_aer.noise import NoiseModel
from qiskit_ibm_runtime import QiskitRuntimeService

def log(**d):
    print(json.dumps(d,default=str,sort_keys=True),flush=True)

def decode_key(key,qc,name):
    # Qiskit displays classical registers in reverse declaration order.
    bits=key.split()
    if name.startswith('cci'):
        assert len(bits)==len(qc.cregs)
        regs=dict(zip((r.name for r in reversed(qc.cregs)),bits))
        p=1+2*int(regs['p_readout'],2);q=1+2*int(regs['q_readout'],2)
        return f'{p}x{q}'
    return key.replace(' ','')

def metrics(dist,name):
    total=sum(dist.values())
    dist={k:v/total for k,v in dist.items()}
    if name.startswith('cci'):
        success=low=0.;violations=[0.,0.,0.]
        for k,v in dist.items():
            p,q=map(int,k.split('x'))
            if p*q==143:success+=v
            diff=(p*q%16)^(143%16)
            if diff==0:low+=v
            for i in range(1,4):violations[i-1]+=v*((diff>>i)&1)
        return dict(success=success,low_constraint=low,product_bit_error=violations)
    return dict(success=sum(v for k,v in dist.items() if int(k,2)==0),
                mean_hamming=sum(k.count('1')*v for k,v in dist.items()),
                within_one=sum(v for k,v in dist.items() if k.count('1')<=1))

def tv(a,b):
    ta,tb=sum(a.values()),sum(b.values())
    return .5*sum(abs(a.get(k,0)/ta-b.get(k,0)/tb) for k in a.keys()|b.keys())

def exact_logical(qc,name):
    bare=qc.remove_final_measurements(inplace=False)
    probs=Statevector.from_instruction(bare).probabilities()
    mapping={}
    for inst in qc.data:
        if inst.operation.name=='measure':
            mapping[qc.find_bit(inst.clbits[0]).index]=qc.find_bit(inst.qubits[0]).index
    assert len(mapping)==qc.num_clbits
    out=Counter()
    for x in np.flatnonzero(probs>1e-14):
        # format register values in the same order as Aer.
        vals=[]
        for reg in reversed(qc.cregs):
            vals.append(''.join(str((int(x)>>mapping[qc.find_bit(c).index])&1) for c in reversed(reg)))
        out[decode_key(' '.join(vals),qc,name)]+=float(probs[x])
    return dict(out)

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--input',required=True)
    p.add_argument('--name',required=True)
    p.add_argument('--run-id',required=True)
    a=p.parse_args()
    root=Path(a.input)
    receipts=list(root.rglob('receipt.json'));assert len(receipts)==1,receipts
    receipt=receipts[0];data=json.loads(receipt.read_text());name=a.name
    assert data['status']=='MEASURED_REAL_QPU' and data['submission_performed'] is True
    assert data['backend']=='ibm_fez' and str(data['workflow_run'])==a.run_id
    assert name in data['selected']
    def load_circuit(kind):
        f=receipt.parent/f'{name}_{kind}.qpy'
        assert hashlib.sha256(f.read_bytes()).hexdigest()==data['circuit_sha256'][f.name]
        with f.open('rb') as stream:
            loaded=qpy.load(stream)
        assert len(loaded)==1
        return loaded[0]
    logical,native=load_circuit('logical'),load_circuit('native')
    observed=next(x for x in data['results'] if x['name']==name)
    actual=observed.get('joint_counts',observed.get('counts'))
    ideal=exact_logical(logical,name)
    out=Path('noise_replay');out.mkdir(exist_ok=True)
    log(audit='QRR_hardware_noise_replay_reference',name=name,job_id=data['job_id'],
        source_run=a.run_id,hardware=metrics(actual,name),ideal=metrics(ideal,name),
        hardware_vs_ideal_tv=tv(actual,ideal),native_qubits=native.num_qubits,
        active_qubits=len({native.find_bit(q).index for i in native.data if i.operation.name!='barrier' for q in i.qubits}),
        hashes_verified=True,new_qpu_jobs=0)
    token=os.getenv('IBM_QUANTUM_API_KEY','').strip()
    if not token:raise RuntimeError('Credential missing for read-only calibration retrieval')
    opts=dict(channel='ibm_quantum_platform',token=token,plans_preference=['open'],region='us-east')
    inst=os.getenv('IBM_QUANTUM_INSTANCE','').strip()
    if inst:opts['instance']=inst
    service=QiskitRuntimeService(**opts)
    backend=service.backend(data['backend'])
    requested=datetime.fromisoformat(data['utc'])
    # Historical lookup may not be available for this credential / platform.
    # Never label a current snapshot as the run-time calibration.
    history_query_error=None;historical=False
    try:
        props=backend.properties(datetime=requested)
        if props is None:raise ValueError('no historical record')
        updated=getattr(props,'last_update_date',None)
        historical=updated is not None and updated<=requested
        if not historical:raise ValueError('historical timestamp not proved')
    except Exception as ex:
        history_query_error=type(ex).__name__
        props=backend.properties(refresh=True);historical=False
    updated=getattr(props,'last_update_date',None) if props is not None else None
    log(audit='QRR_replay_calibration',name=name,backend=backend.name,
        requested_timestamp=requested,historical=historical,calibration_timestamp=updated,
        captured_at=datetime.now(timezone.utc),history_query_error=history_query_error,new_qpu_jobs=0)
    if props is not None:
        (out/'calibration.json').write_text(json.dumps(props.to_dict(),default=str,indent=2))
    modes=[('ideal_native',False,False,False,2048),
           ('readout_only',False,True,False,512),
           ('depolarization_only',True,False,False,512),
           ('relaxation_only',False,False,True,512),
           ('combined',True,True,True,512)]
    for i,(mode,g,r,t,shots) in enumerate(modes):
        model=None
        if mode!='ideal_native':
            kwargs=dict(gate_error=g,readout_error=r,thermal_relaxation=t)
            if props is not None:
                model=NoiseModel.from_backend_properties(props,dt=backend.dt,**kwargs)
            else:model=NoiseModel.from_backend(backend,**kwargs)
        sim=AerSimulator(method='matrix_product_state',enable_truncation=True,max_parallel_threads=2,
                         max_parallel_experiments=1,max_parallel_shots=1,
                         **({'noise_model':model} if model is not None else {}))
        result=sim.run(native,shots=shots,seed_simulator=2089+i).result()
        if not result.success:raise RuntimeError('Aer simulation failed')
        raw=result.get_counts()
        counts=Counter()
        for k,v in raw.items():counts[decode_key(k,native,name)]+=int(v)
        assert sum(counts.values())==shots
        record=dict(audit='QRR_hardware_noise_replay',name=name,mode=mode,shots=shots,
           metrics=metrics(counts,name),hardware_metrics=metrics(actual,name),ideal_metrics=metrics(ideal,name),
           tv_vs_hardware=tv(counts,actual),tv_vs_ideal=tv(counts,ideal),historical_calibration=historical,
           calibration_timestamp=updated,new_qpu_jobs=0)
        if model is not None:
            record['noise_instructions']=model.noise_instructions
            record['noise_qubit_count']=len(model.noise_qubits)
        log(**record)
        (out/f'{mode}.json').write_text(json.dumps(dict(**record,counts=counts),default=str,indent=2))
    # Gate-level relaxation model does not reconstruct unrecorded idle
    # delays, drift during execution, crosstalk or coherent control errors.
    log(audit='QRR_replay_complete',name=name,new_qpu_jobs=0)

if __name__=='__main__':main()
