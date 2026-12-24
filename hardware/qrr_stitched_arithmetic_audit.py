"""Reversible block-addition stitching audit, independent of factor recovery."""
import json
import random
from collections import Counter


def circuit(width, block):
    """|a,b,z,0> -> |a,b,z XOR (a+b mod 2**width),0>."""
    blocks = [(i, min(block, width-i)) for i in range(0,width,block)]
    links = list(range(3*width,3*width+len(blocks)-1))
    scratch = list(range(3*width+len(links),
                         3*width+len(links)+min(block,width-1)))
    gates = []
    def carry_chain(start, length, cin, cout):
        g = []
        for j in range(length if cout is not None else length-1):
            a,b,t = start+j,width+start+j,scratch[j]
            c = cin if j==0 else scratch[j-1]
            g.append((a,b,t))
            if c is not None:
                g.extend([(a,c,t),(b,c,t)])
        return g
    for idx,(start,length) in enumerate(blocks):
        cin = links[idx-1] if idx else None
        cout = links[idx] if idx<len(links) else None
        chain = carry_chain(start,length,cin,cout)
        gates.extend(chain)
        for j in range(length):
            z = 2*width+start+j
            gates.extend([(start+j,z),(width+start+j,z)])
            c = cin if j==0 else scratch[j-1]
            if c is not None: gates.append((c,z))
        if cout is not None: gates.append((scratch[length-1],cout))
        gates.extend(reversed(chain))
    # Erase retained inter-block carry bits in reverse order.
    for idx in reversed(range(len(links))):
        start,length = blocks[idx]
        cin = links[idx-1] if idx else None
        cout = links[idx]
        chain = carry_chain(start,length,cin,cout)
        gates.extend(chain)
        gates.append((scratch[length-1],cout))
        gates.extend(reversed(chain))
    return 3*width+len(links)+len(scratch),gates


def simulate(gates,x):
    for gate in gates:
        if all(x>>c&1 for c in gate[:-1]):
            x ^= 1<<gate[-1]
    return x


def expected(w,x):
    mask = (1<<w)-1
    a,b = x&mask,(x>>w)&mask
    return x ^ (((a+b)&mask)<<(2*w))


def audit(width,block):
    n,g = circuit(width,block)
    nr,ref = circuit(width,width)
    rng = random.Random(4217+width*100+block)
    m = (1<<width)-1
    if width<=4:
        inputs = list(range(1<<(3*width)))
    else:
        inputs = [rng.randrange(1<<(3*width)) for _ in range(512)]
    # Explicit carry propagation across each block boundary and across all blocks.
    for k in range(1,width+1):
        a = (1<<k)-1
        for z in (0,m):
            inputs.extend([a|(1<<width)|(z<<(2*width)),
                           1|(a<<width)|(z<<(2*width))])
    for x in inputs:
        t = expected(width,x)
        assert simulate(g,x)==t==simulate(ref,x)
        assert simulate(reversed(g),t)==x
    # Sparse exact complex superposition with an untouched external reference.
    # The reference bit tags coherent branches, including across block boundaries.
    states = {}
    for x in inputs[:64]+inputs[-min(64,len(inputs)):]:
        tag = rng.randrange(2)
        key = x|(tag<<max(n,nr))
        states[key] = complex(rng.uniform(-1,1),rng.uniform(-1,1))
    norm = sum(abs(v)**2 for v in states.values())**.5
    states = {x:v/norm for x,v in states.items()}
    observed = {simulate(g,x):v for x,v in states.items()}
    reference = {simulate(ref,x):v for x,v in states.items()}
    target = {expected(width,x):v for x,v in states.items()}
    err = sum(abs(observed.get(k,0)-target.get(k,0))**2 for k in observed.keys()|target.keys())**.5
    assert observed==reference==target
    def metrics(q,gs):
        c=Counter(len(i)-1 for i in gs)
        return dict(qubits=q,ancillas=q-3*width,cx=c[1],ccx=c[2])
    return dict(width=width,block=block,basis_cases=len(inputs),
                coherent_branches=len(states),amplitude_error=err,
                clean_ancillas=True,stitched=metrics(n,g),
                monolithic=metrics(nr,ref))


if __name__=='__main__':
    for w,b in [(4,2),(8,4),(16,8),(24,8),(32,8)]:
        print(json.dumps(audit(w,b)),flush=True)
