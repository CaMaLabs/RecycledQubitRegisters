"""Outcome-blind CCI conditioning-retention metrics.

Use calibration/training shots, not factor success, for optimization selection.
Held-out factor recovery is an independent evaluation. All shots are counted.
Encoded-coordinate retention must be reported separately from direct readout.
"""
from math import sqrt

def wilson_lower(hits,shots,z=1.96):
    if not shots:return 0.0
    p=hits/shots
    return (p+z*z/(2*shots)-z*sqrt(p*(1-p)/shots+z*z/(4*shots*shots)))/(1+z*z/shots)

def retention(decoded_counts,width,N,p_min,p_max,excluded_small_primes=()):
    """Score public support and the coherent low-product constraint.

    This does not compare p*q with N in full; only low width bits.
    The optimizer never receives the full factor-success count.
    """
    m=width-2;mask=(1<<m)-1;mod=1<<width
    total=pc=qc=joint=0
    for bit,count in decoded_counts.items():
        x=int(bit,2) if isinstance(bit,str) else int(bit)
        p=(1<<(width-1))+1+2*(x&mask);q=1+2*(x>>m)
        support=p_min<=p<=p_max and all(p%r for r in excluded_small_primes)
        compat=(p*q-N)%mod==0
        total+=count
        pc+=count*support;qc+=count*compat;joint+=count*(support and compat)
    if not total:raise ValueError("No shots")
    return dict(shots=total,public_support_count=pc,quotient_constraint_count=qc,joint_retention_count=joint,
                public_support_retention=pc/total,quotient_constraint_retention=qc/total,
                joint_conditioning_retention=joint/total,retention_lower_95=wilson_lower(joint,total))

def pareto_front(rows):
    """Find nondominated resource/retention options after feasibility check.

    Each row is evaluated on independent calibration/training shots and
    verified exact ideal constraints upstream. Compare matching priors,
    readout types and target only. No factor recovery enters this function.
    """
    feasible=[r for r in rows if r.get('ideal_constraints_verified') and r.get('resource_feasible')]
    out=[]
    for a in feasible:
        ca,ra=a['native_twoq'],a['retention_lower_95']
        if not any(b['native_twoq']<=ca and b['retention_lower_95']>=ra and
                   (b['native_twoq']<ca or b['retention_lower_95']>ra) for b in feasible):
            out.append(a)
    return sorted(out,key=lambda r:(r['native_twoq'],-r['retention_lower_95'],r.get('native_depth',0)))

if __name__=='__main__':
    # Two toy words: one satisfies the public low-product constraint, one not.
    w=4;m=w-2;p0=(1<<(w-1))+1;N=143
    p=11;q=N*pow(p,-1,1<<w)%(1<<w);x=(p-p0)//2|((q>>1)<<m)
    a=retention({x:3,x^(1<<m):1},w,N,9,15)
    assert a['shots']==4 and a['joint_retention_count']==3
    assert 0<a['retention_lower_95']<a['joint_conditioning_retention']
    print("PASS")
