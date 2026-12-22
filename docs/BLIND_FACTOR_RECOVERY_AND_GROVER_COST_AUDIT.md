# Blind factor recovery, full product constraints and amplitude-amplification cost audit

Date: 2026-12-22 UTC. **Qiskit Aer simulations only** (no real QPU shots).
CI exact conditional factor recovery:
https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/50963824145
One-round standard Grover full-product oracle baseline:
https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/50964058994

## What changed versus prior experiments

These are **actual factor readouts** checked against the entire public input
N, rather than partial arithmetic Bell/CHSH state witnesses. Oracle and
candidate-superposition preparation use only public N, selected factor
register widths and exact reversible ANF multiplication; correct factors
are checked *after* measurement. No factors are hardwired into quantum gates.

Crucial: the N143 search space contains 64 ordered odd factor candidates
with two correct ordered pairs (11,13),(13,11). N209 contains 128 odd
candidate pairs, with one correct pair (11,19), because factor register
widths differ. These widths deliberately exclude trivial pairs (1,N).
The circuits are small-scale feasibility benchmarks, not scalable crypto.

## A. Conditioning/postselection without amplification

Exact uniform initial-preparation probability of a correct pair:
N143 = 2/64 = **3.125%** (32 preparations per hit, on average).
N209 = 1/128 = **0.78125%** (128 preparations per hit, on average).

A 2048-shot Qiskit Aer experiment was performed independently at each
low-product width, including **all** product bits. Observed raw counts:

| Target | Product constraint bits | Accepted | Correct full factors | Raw correct / 2048 |
|---|---:|---:|---:|---:|
| 143 | 3 | 498 | 68 | 3.32% |
| 143 | 4 | 255 | 72 | 3.52% |
| 143 | 5 | 208 | 73 | 3.56% |
| 143 | 8 (FULL) | 67 | 67 | 3.27% |
| 209 | 3 | 480 | 18 | 0.88% |
| 209 | 4 | 230 | 16 | 0.78% |
| 209 | 5 | 112 | 16 | 0.78% |
| 209 | 9 (FULL) | 22 | 22 | 1.07% |

Full-product filtering makes P(correct | accepted)=100%, but does **not**
raise the probability of success *per physical circuit preparation*.
The expected chance stays 2/64 or 1/128. Apparent raw rate fluctuations
come from shot noise. More product bits also require more gates.

## B. Coherent one-round full-product Grover reference

Unlike offline postselection, this phase oracle computes all product
bits, compares with public N, flips a phase ancilla, uncomputes the product,
and performs one standard Grover inversion-about-mean. Correct factor
pairs are **not** preloaded in the oracle. Results from 1024 Aer shots
per arm; baseline and amplified runs independently sampled.

| Target | 0 rounds (hits/1024) | 1 round (hits/1024) | Theoretical 1-round probability | 1-round logical depth | MCX gates |
|---|---:|---:|---:|---:|---:|
| 143 | 32 (3.125%) | 280 (27.34%) | 25.83% | 138 | 106 |
| 209 | 4 (0.391%, shot noise; theory 0.781%) | 66 (6.45%) | 6.89% | 276 | 236 |

The success-rate increase is **expected Grover amplification**, not a
new quantum algorithm. Do not compare amplified 209 66 hits with the noisy
four-hit baseline and infer exact 16.5x speedup; theoretical ratio
is about 8.81x (6.89/0.781).

## C. Actual computational costs and limits

The optimized classical trial-division reference finds each factorization
in **five odd-divisibility tests** (testing 3,5,7,9,11). Better classical
algorithms can also exploit parity, modular arithmetic, and `gcd`.

In contrast, even one Grover iteration needs:
- N143: **106 logical multi-controlled X gates** in its oracle and
  diffuser, plus 22 CCX gates, and expected ~1/0.2583 = 3.87
  full circuit preparations per correct hit.
- N209: **236 logical multi-controlled X gates** plus 28 CCX gates,
  and expected ~1/0.0689 = 14.52 full circuit preparations per hit.
- These MCX are high-cost abstractions, **not** one physical two-qubit
  gate each. Actual native depth and error rates are substantially higher.
- Both examples are trivially classically factorable. There is **no**
  demonstrated end-to-end quantum speedup, and the algorithmically
  improved raw probability comes from standard Grover amplification.

The CHSH arithmetic-conditioned witness previously observed on real IBM
Fez remains valid as an experimental quantum-correlation result, but it
does **not** confer a factoring advantage for free.

## Next research decision

Before using more QPU allocation, study whether arithmetic-conditioned
projection can replace expensive full-product oracle operations in a
*coherent* amplitude-amplification or adaptive strategy. Compare
candidate information per CZ gate, total preparations, feed-forward costs,
and a classical solver using the same public modular constraints. Any
claimed asymptotic advantage needs a complexity argument with postselection
probabilities explicitly counted. A validated small example alone is not
cryptanalytic significance.

Code: `hardware/qrr_blind_factor_recovery_cost_benchmark.py` and
`hardware/qrr_blind_factor_grover_baseline.py`.
