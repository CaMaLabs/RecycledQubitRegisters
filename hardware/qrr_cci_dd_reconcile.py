"""Read-only reconciliation of the two existing DD jobs. Never submits."""
import json,os
from pathlib import Path
from datetime import datetime,timezone
from qiskit_ibm_runtime import QiskitRuntimeService
from qrr_cci_dd_provenance import outcomes
p=Path('results/real_qpu/cci_dd_provenance')
d=json.loads((p/'receipt.json').read_text())
d['reconciled_at_utc']=datetime.now(timezone.utc).isoformat()
d['read_only']=True
out=p/'reconciled_receipt.json'
def save():out.write_text(json.dumps(d,indent=2,default=str)+'\n')
save()
opts=dict(channel='ibm_quantum_platform',token=os.environ['IBM_QUANTUM_API_KEY'],plans_preference=['open'],region='us-east')
if os.getenv('IBM_QUANTUM_INSTANCE'):opts['instance']=os.environ['IBM_QUANTUM_INSTANCE']
s=QiskitRuntimeService(**opts)
selected=[m for m in d['preflight'] if m['eligible']]
for j in d['jobs']:
    if not j.get('job_id'):continue
    try:
        job=s.job(j['job_id'])
        status=str(job.status())
        j['reconciled_hardware_job_status']=status
        if status.upper().split('.')[-1]=='DONE':
            result=job.result(timeout=90);assert len(result)==len(selected)
            j['measurements']=[dict(**m,**outcomes(m,pub)) for m,pub in zip(selected,result)]
            j['status']='MEASURED_REAL_QPU'
        try:j['usage']=job.metrics().get('usage')
        except Exception as e:j['usage_error']=type(e).__name__
    except Exception as e:j['reconciliation_error']=type(e).__name__
    save()
    print(json.dumps(dict(arm=j['arm'],job_id=j['job_id'],status=j['status'],job_status=j.get('reconciled_hardware_job_status'),usage=j.get('usage'),error=j.get('reconciliation_error')),default=str),flush=True)
d['status']='MEASURED_MATCHED_REAL_QPU' if len(d['jobs'])==2 and all(j['status']=='MEASURED_REAL_QPU' for j in d['jobs']) else 'PARTIAL_OR_PENDING'
save()
