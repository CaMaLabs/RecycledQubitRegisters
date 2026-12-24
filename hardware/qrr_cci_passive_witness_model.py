"""Passive phase witness versus reusable syndrome extraction (phenomenological model).
Three data qubits in a phase-flip repetition code, X-basis readout.
No gate-level or hardware fidelity claim; no postselection.
"""
import json
import numpy as np

def trial(seed, shots, rounds, common_p, independent_p, syndrome_p, extra_p, witness_p):
    rng=np.random.default_rng(seed)
    common=rng.random((rounds,shots))<common_p
    local=rng.random((rounds,shots,3))<independent_p
    witness=np.logical_xor(np.logical_xor.reduce(common,axis=0),rng.random(shots)<witness_p)
    plain=np.zeros((shots,3),dtype=bool)
    active=plain.copy()
    for i in range(rounds):
        flips=local[i]^common[i,:,None]
        plain^=flips
        active^=flips
        # Two commuting X parity checks; reusable syndrome ancilla measured/reset between checks.
        s0=(active[:,0]^active[:,1])^(rng.random(shots)<syndrome_p)
        s1=(active[:,1]^active[:,2])^(rng.random(shots)<syndrome_p)
        active[:,0]^=s0&~s1
        active[:,1]^=s0&s1
        active[:,2]^=~s0&s1
        active^=rng.random((shots,3))<extra_p
    return plain.sum(1)>=2,active.sum(1)>=2,witness

def report(rounds,common_p,independent_p):
    args=(100000,rounds,common_p,independent_p,.015,.003,.025)
    train=trial(729,*args)
    test=trial(831,*args)
    out={}
    for i,name in enumerate(("baseline","active")):
        err,w=train[i],train[2]
        # Fit a one-bit frame correction on independent calibration data, then freeze.
        rule=[bool(err[w==b].mean()>.5) if np.any(w==b) else False for b in (False,True)]
        e,wt=test[i],test[2]
        corrected=e^np.asarray(rule)[wt.astype(int)]
        out[name]=float(1-e.mean())
        out["passive" if i==0 else "combined"]=float(1-corrected.mean())
        out[name+"_witness_rule"]=rule
        out[name+"_conditional_error"]=[float(e[wt==b].mean()) if np.any(wt==b) else None for b in (False,True)]
    return dict(rounds=rounds,common_p=common_p,independent_p=independent_p,shots_per_arm=args[0],
                syndrome_error=.015,extra_data_flip_per_cycle=.003,witness_error=.025,**out)

if __name__=="__main__":
    for p in (0.,.06,.18):
        for r in (1,2,4,8):
            print(json.dumps(report(r,p,.04)),flush=True)
