"""Reusable hardware provenance for QRR experiments.
Calibration is metadata and evidence, not an assumed guarantee of circuit fidelity.
"""
import hashlib,json
from datetime import datetime,timezone
from pathlib import Path

EMPIRICAL_REFERENCE=Path('results/real_qpu/calibration/fez_empirical_2026-12-24Z.json')

def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def snapshot(backend,out,label):
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    props=backend.properties(refresh=True)
    if props is None:raise RuntimeError('Calibration unavailable; hardware provenance incomplete.')
    path=out/f'calibration_{label}.json'
    data=dict(backend=backend.name,captured_at_utc=datetime.now(timezone.utc).isoformat(),
              calibration_timestamp=getattr(props,'last_update_date',None),properties=props.to_dict())
    path.write_text(json.dumps(data,default=str,indent=2)+'\n')
    return dict(backend=backend.name,captured_at_utc=data['captured_at_utc'],
        calibration_timestamp=str(data['calibration_timestamp']),snapshot=path.name,
        calibration_sha256=sha256(path),empirical_reference=str(EMPIRICAL_REFERENCE),
        empirical_reference_sha256=sha256(EMPIRICAL_REFERENCE))

def attach(circuit,provenance):
    circuit.metadata=dict(circuit.metadata or {},qrr_hardware_provenance=provenance)
    return circuit
