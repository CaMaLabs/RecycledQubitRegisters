# First-measurement factor recovery: coherent arithmetic constraint audit

Date: 2026-12-22 UTC.
GitHub Actions: https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/51123107173
Code: `hardware/qrr_first_readout_factor_constraint_benchmark.py`

## Exact question

Can one quantum circuit with one **final factor-register measurement**
recover unknown factors of N=143 or N=209 with >=99% unconditional
probability after **one** coherent arithmetic selection round, without
postselection or hidden factor inputs?

Tested: one standard phase-mark/diffuser round with exact ANF low-product
oracle constraints; k=3,4,5 and complete k=8/9 product. The quantum phase
mark is controlled by public N only. Full product check at the FINAL classical
verification is common to all arms. Circuits have one final measurement and
no acceptance filter. Expected outcomes independently calculated by counting
candidate factor pairs offline for validation.

| N | oracle product bits | ideal first-shot p (one round) | 1024-shot observed p | logical MCX | logical depth |
|---:|---:|---:|---:|---:|---:|
| 143 | 3 | 12.50% | 11.13% | 2 | 13 |
| 143 | 4 | 19.53% | 17.19% | 2 | 24 |
| 143 | 5 | 21.53% | 20.31% | 26 | 55 |
| 143 | 8 FULL | 25.83% | 22.85% | 106 | 138 |
| 209 | 3 | 3.125% | 3.22% | 2 | 15 |
| 209 | 4 | 4.883% | 4.10% | 2 | 25 |
| 209 | 5 | 5.908% | 4.98% | 26 | 57 |
| 209 | 9 FULL | 6.886% | 5.86% | 236 | 276 |

Sampling variation is expected. Earlier one-round jobs had different
measured rates but were consistent with the same exact formulas.

Full oracle theoretical single-shot success after r **internal**
standard Grover iterations (not one-round, not novel):
P_r=sin^2((2r+1)*asin(sqrt(M/T))) where M=#real factors,
T=#candidate pairs.

N143: M=2,T=64: r=4 gives 99.918% theoretical success,
but 4 full oracle/uncompute/diffuser rounds, about 424 logical
MCX gate instances at the unoptimized repeated-block level.

N209: M=1,T=128: r=8 gives 99.562% theoretical success,
but 8 oracle rounds, about 1,888 logical MCX instances.
These counts are before decomposition into native 2-qubit gates,
routing, error correction, or actual hardware noise. Values are
analytical, NOT new 4- or 8-round hardware measurements.

**One final readout can approach 99% with many coherent internal oracle
rounds**, but the user target of ONE SELECTION ROUND achieving 99%
was NOT met. Arithmetic partial-marked set contains many false factors;
Grover amplifies them just as eagerly as the right factors. Even when a
full-product oracle identifies the right marked set, a single ordinary
Grover iteration does not yield 99% on these search spaces.

For known p=a, direct classical q=N//a with validation N%a==0 remains
far cheaper than quantum preparation/measurement. Conditional uniqueness
after a successful full-product measurement does not change this.

This experiment tests standard Grover-style selection with partial
arithmetic oracles; it is NOT a general impossibility proof about all
possible quantum algorithms, exact amplitude amplification with tailored
phases, or special-number factoring circuits.

## QRR topology caveat

A prior QRR topology-optimized physical N209 CHSH run
https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/51011662301
reported S=2.34955 +/- 0.13762 versus earlier baseline S=2.49250
+/- 0.13549, from different hardware sessions. Thus lower compiler
error proxies did **NOT** establish better actual CHSH coherence, and
these independent runs cannot determine a statistically meaningful
hardware improvement. Future paired interleaved hardware comparison
is required. It must not be described as a demonstrated fidelity gain.

## Decision

Next theoretically important optimization: make the coherent arithmetic
phase oracle less expensive **per useful constrained factor** than the
full-product multiplier while retaining specificity. Compare physical
CZ, native depth and per-preparation factor success with no
free postselection, and explicitly compare with a classical modular
constraint solver.
