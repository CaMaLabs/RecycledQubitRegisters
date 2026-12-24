"""Generic recursive phase interference witness; known phase patterns only.
No factor oracle, no hardware usage, no post-selection.
"""
import cmath,json,math
def butterfly(v,w):
    v=list(v)
    for bit in range(w):
        step=1<<bit
        for start in range(0,len(v),2*step):
            for i in range(start,start+step):
                a,b=v[i],v[i+step]
                v[i]=(a+b)/math.sqrt(2)
                v[i+step]=(a-b)/math.sqrt(2)
    return v
def run():
    for w in (2,3,4):
        n=1<<w
        for label in range(n):
            for error in (0.,0.1,0.3,math.pi/2):
                # Known Walsh phase pattern plus a controlled phase offset on bit 0.
                v=[(-1)**((x&label).bit_count())*cmath.exp(1j*error*(x&1))/math.sqrt(n) for x in range(n)]
                out=butterfly(v,w)
                p=[abs(z)**2 for z in out]
                assert abs(sum(p)-1)<1e-10
                assert abs(p[label]-math.cos(error/2)**2)<1e-10
                assert abs(p[label^1]-math.sin(error/2)**2)<1e-10
                assert sum(p[x] for x in range(n) if x not in (label,label^1))<1e-10
                print(json.dumps(dict(width=w,known_phase_label=label,phase_error_rad=error,
                    matched_probability=p[label],complement_probability=p[label^1],
                    other_probability=sum(p[x] for x in range(n) if x not in (label,label^1)))))
if __name__=='__main__':run()
