"""Per-register passive Ramsey witness: circular phase correction (model only).
Each segment has distinct local drift plus global drift and independent noise.
The witness is isolated throughout the segment; only prepare/read/reset.
A binary Y readout is mapped to a rotation using independent calibration samples.
"""
import json
import numpy as np

def samples(seed,n,cycles,rho,local_sigma=.65,global_sigma=.15,private_sigma=.25):
    r=np.random.default_rng(seed)
    g=r.normal(0,global_sigma,(n,cycles,1))
    local=r.normal(0,local_sigma,(n,cycles,2))
    data=g+local+r.normal(0,private_sigma,(n,cycles,2))
    witness=g+rho*local+np.sqrt(1-rho*rho)*r.normal(0,local_sigma,(n,cycles,2))+r.normal(0,private_sigma,(n,cycles,2))
    def read(p): return r.random(p.shape)<(1+0.96*np.sin(p))/2
    return data,read(witness),read(witness.sum(1))

def train(data,witness):
    return np.array([[np.angle(np.exp(1j*data[...,j][witness[...,j]==b]).mean())
                      for b in (False,True)] for j in range(2)])

def apply(w,angles):
    return np.stack([angles[j,w[...,j].astype(int)] for j in range(2)],axis=-1)

def fidelity(ph):
    return float(np.mean((1+np.cos(ph))/2))

def run(cycles,rho):
    train_d,train_w,train_final=samples(11,100000,cycles,rho)
    test_d,test_w,test_final=samples(41,100000,cycles,rho)
    segment=train(train_d,train_w)
    final=train(train_d.sum(1),train_final)
    wrong=train(train_d,train_w[...,::-1])
    phase=test_d.sum(1)
    per_segment=apply(test_w,segment).sum(1)
    return dict(cycles=cycles,local_phase_correlation_parameter=rho,shots=100000,
        baseline=fidelity(phase),passive_final=fidelity(phase-apply(test_final,final)),
        local_recursive=fidelity(phase-per_segment),
        wrong_register_control=fidelity(phase-apply(test_w[...,::-1],wrong).sum(1)),
        local_rotation_radians=segment.tolist(),
        logical_register_proxy="single effective phase; no gate-level or hardware claim",
        no_postselection=True)
if __name__=="__main__":
    for r in (0.,.5,.9,1.):
        for c in (1,2,4,8): print(json.dumps(run(c,r)),flush=True)
