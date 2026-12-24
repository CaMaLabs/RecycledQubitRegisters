import math,json,random,os
from sympy import isprime
from fractions import Fraction
rng=random.Random(81231)
def prime(lo,hi):
 while True:
  p=rng.randrange(lo,hi)|1
  if p<hi and isprime(p):return p
def count(lo,hi,m,allowed):
 return sum((hi-r)//m-(lo-1-r)//m for r in allowed)
def amplify(p,k):return math.sin((2*k+1)*math.asin(math.sqrt(p)))**2
def residues(N,m):
 squares={x*x%m for x in range(m)}
 return [d for d in range(m) if (N+d*d)%m in squares]
def run(w,mode):
 L=1<<(w-1);H=(1<<w)-1
 for trial in range(24):
  p=prime(L,H+1)
  if mode=='close':
   q=prime(max(L,p-(1<<max(4,w//2))),min(H+1,p+(1<<max(4,w//2))))
  elif mode=='wide':
   p=prime(L,L+(1<<(w-3)));q=prime(H-(1<<(w-3)),H+1)
  else:q=prime(L,H+1)
  if p==q:continue
  p,q=sorted((p,q));N=p*q;d=(q-p)//2
  # Public bounds from width only, or explicitly promised close-factor gap.
  hi=min((H-L)//2, (1<<max(4,w//2))//2) if mode=='close' else (H-L)//2
  assert d<=hi
  # Tighten using N and public bounds, not the actual factors.
  hi=min(hi,(N//L-L)//2,(H-(N+H-1)//H)//2)
  assert d<=hi
  assert math.isqrt(N+d*d)**2==N+d*d
  # Semiprime has one nonnegative difference within the allowed interval.
  # Modular constraints are periodic, so count exact support without enumerating candidates.
  for m in (1,16,64,256,1024,4096,16384,65536):
   allowed=residues(N,m);size=count(0,hi,m,allowed)
   assert d%m in allowed and size>=1
   prob=1/size
   # Classical sieve setup cost is explicit; quantum uniform preparation over
   # allowed residues and unequal-length progressions is NOT yet implemented.
   print(json.dumps(dict(width=w,mode=mode,trial=trial,modulus=m,domain=hi+1,support=size,residue_count=len(allowed),initial=prob,one_round=amplify(prob,1),uniform_initial=1/(hi+1),uniform_one=amplify(1/(hi+1),1),sieve_setup_iterations=m,ideal_state_preparation=True)),flush=True)

# Independent finite-domain checks: arbitrary synthetic odd constants, both
# passing and failing predicates, and windows spanning partial modular periods.
def audit_modular_constraints():
    cases=0
    for N in (3, 11, 21, 35, 55, 77, 101):
        for m in (1, 4, 16, 32, 64):
            allowed=residues(N,m)
            for lo,hi in ((0,0),(0,17),(3,33),(5,129)):
                # Direct existential square witness, independent of the set
                # construction and periodic interval formula used above.
                direct=[d for d in range(lo,hi+1)
                        if any((x*x-N-d*d)%m==0 for x in range(m))]
                predicted=[d for d in range(lo,hi+1) if d%m in allowed]
                assert direct==predicted
                assert count(lo,hi,m,allowed)==len(direct)
                cases+=1
    print(json.dumps(dict(audit='modular_constraint_count',cases=cases,
        passed=True,quantum_preparation_verified=False)),flush=True)

audit_modular_constraints()

w=int(os.environ.get('WIDTH','16'))
for mode in ('close','random','wide'):run(w,mode)
