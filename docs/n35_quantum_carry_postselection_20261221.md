# N=35 carry-conditioned quantum factoring pilot

## Purpose

Compare three candidate-selection strategies for factoring public N=35:

1. **Plain sampling:** four candidate qubits in uniform superposition; measure candidate and a reversible six-bit product register.
2. **Carry-boundary post-selection:** coherently mark assignments satisfying p*q ≡ 35 (mod 8) using a reversible, **three-bit truncated multiplier**; amplify one Grover iteration; measure full product afterwards.
3. **Full-product oracle:** coherently mark p*q == 35 (using the full six-bit multiplier); amplify twice and measure.

Variables are the four unknown bits a,b,c,d in odd 3-bit factors p=1+2a+4b and q=1+2c+4d. The arithmetic oracle is generated from public multiplication terms 2a,4b,2c,4d,4ac,8ad,8bc,16bd plus constant 1. It is NOT a hand-coded lookup of (5,7)/(7,5). All sixteen input basis states are tested with reversible forward/uncompute arithmetic.

The low-bit boundary has four valid assignments, of which only two factor 35. The exact full-product oracle has two marked states out of sixteen. Expected probabilities for ideal measurement:

| Strategy | Mod-8 postselection | Exact factors |
| --- | --- | --- |
| Plain | 4/16 | 2/16 = 12.5% |
| Low-boundary Grover (1 iteration) | 100% | 50% |
| Full-product Grover (2 iterations) | 100% | sin²(5·arcsin(sqrt(2/16))) ≈ 94.53% |

The full oracle still requires a phase mark + diffuser; the low-boundary oracle should be shallower. Count gate resources and empirical shots, not only accepted outcomes.

## Run on the existing Ubuntu QRR venv

```bash
cd /mnt/compute-swarm-data/lwe-research/LWE_GeometryLab
source ~/ibm-6c2q-venv/bin/activate
git -C /path/to/RecycledQubitRegisters fetch origin main:refs/remotes/origin/main
git -C /path/to/RecycledQubitRegisters restore --source=origin/main -- hardware/qrr_n35_quantum_carry_postselection.py
cd /path/to/RecycledQubitRegisters
python -u hardware/qrr_n35_quantum_carry_postselection.py --shots 2048 | tee /tmp/qrr_n35_carry.jsonl
```

Replace /path/to/RecycledQubitRegisters with the actual checkout. If no checkout exists, clone your private repository first.

## Interpretation and next steps

This is a low-dimensional factoring constraint experiment, not Shor order finding or evidence of an RSA break. Factoring 35 is classically trivial; the reference lower bound is the classical enumeration of 16 candidate assignments. An actual quantum advantage would require improved end-to-end resource scaling, not only higher exact-factor shot rates.

Compare with the repository's established N=35 Shor and recycled-qubit arithmetic circuits at matched native gate costs; only then attempt an IBM Fez hardware pilot. The program makes **zero IBM/QPU submissions**. Unlike a one-off simulator demonstration, factor-carry boundary marks are computed coherently and uncomputed before diffusion. For extension to N=209, larger candidate registers and general multiplication/carry propagation are essential; successful N=35 selection is not itself a scalability result.
