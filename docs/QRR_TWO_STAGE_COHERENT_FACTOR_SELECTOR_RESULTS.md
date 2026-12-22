# Two-stage coherent low-product preselection before full-factor oracle: audited result

**Date:** 2026-12-22 UTC  
**GitHub Actions verified both jobs SUCCESS:** https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/51124616921  
**Code:** `hardware/qrr_two_stage_coherent_arithmetic_factor_selection.py`

## Hypothesis

A low-cost reversible phase marking oracle for low product bits may
increase the useful candidate amplitudes before performing one expensive
full-product oracle, without postselection. Use public N only to mark
`p*q mod 2^k = N mod 2^k`, and final exact `p*q=N`; no factors are
embedded in the circuit. Each phase stage applies compute/phase/uncompute
and a global diffuser. Exactly ONE final factor-register measurement
per circuit preparation.

The extra low-bit stage(s) are *themselves coherent Grover operations*;
this is a staged amplification architecture, not a zero-iteration
algorithm or a novel complexity improvement. All gates and stages count.

Each test uses Qiskit Aer simulation for 2048 shots and an independent
classical amplitude-vector calculation over the entire candidate space.
Agreement checked to six approximate binomial standard errors; all
16 test arms and both CI jobs passed.

## Confirmed results, one FULL-product oracle round

| N | Partial product bits | Partial coherent rounds | Full coherent rounds | Ideal first-measurement factor probability | Observed correct / 2048 | Logical MCX gates | Logical MCX per expected correct measurement |
|---|---:|---:|---:|---:|---:|---:|---:|
| 143 | none | 0 | 1 | 25.8301% | 500/2048 = 24.414% | 106 | 410.4 |
| 143 | 4 | 1 | 1 | 42.4927% | 870/2048 = 42.480% | 108 | 254.2 |
| 143 | 5 | 1 | 1 | 48.0659% | 979/2048 = 47.803% | 132 | 274.6 |
| 209 | none | 0 | 1 | 6.8855% | 137/2048 = 6.689% | 236 | 3427.5 |
| 209 | 4 | 1 | 1 | 12.0165% | 236/2048 = 11.523% | 238 | 1980.6 |
| 209 | 5 | 1 | 1 | 15.2218% | 308/2048 = 15.039% | 262 | 1721.2 |
| 209 | 5 | 2 | 1 | 17.6705% | 353/2048 = 17.236% | 288 | 1629.8 |

The 4-bit preselection with one extra low-bit Grover round adds only
two logical MCX operations to the baseline one-full-oracle circuit for
both targets. It improves **expected** probability per initial
preparation by 1.64x (N143) and 1.75x (N209), and reduces modeled
logical MCX per successful factor readout by ~38% and ~42% respectively.

N209's best tested cost-efficiency is 5-bit preselection twice plus
one full-product oracle: expected 17.67% vs standard one-round 6.89%,
at 288 vs 236 MCX logical gates, reducing modeled expected MCX per hit
from ~3427 to ~1630 (~52% lower).

## Two full-oracle comparisons

| N | Stages | Expected success | MCX | MCX / expected hit |
|---|---|---:|---:|---:|
| 143 | full x2 | 60.2425% | 212 | 351.9 |
| 143 | low5 x1 + full x2 | 69.8714% | 238 | 340.6 |
| 209 | full x2 | 18.3370% | 472 | 2574.0 |
| 209 | low5 x1 + full x2 | 27.5670% | 498 | 1806.5 |

## Critical caveats

1. **Simulation only. No IBM QPU job submitted.** Physical error rates
   of the full-product multi-controlled oracle can be prohibitive.
2. The metric is logical MCX count per *expected* success, not native
   CZ/T gate/latency/fault-tolerant volume. MCX arity varies substantially,
   so equal MCX counts are not equal hardware costs.
3. More than one coherent round occurs internally, even though there
   is one final measurement. This does NOT meet the previous one-round
   >=99% target. Best tested first readout was 48.1% (N143) and 17.7%
   (N209) in the same one-full-query budget.
4. N143 and N209 are trivially classically factored via five odd
   divisibility tests. **No advantage over classical factoring**.
5. This is a particular staged amplitude-amplification strategy. It
   does not establish a novel asymptotic complexity or a quantum speedup
   over optimized multi-phase amplitude amplification.
6. Real physical resource comparison requires native transpilation,
   calibration-aware topological routing, and a fair comparison at
   matched physical gate cost, including ancillas and feed-forward.
7. Any future protocol using low-bit postselection must charge rejected
   attempts, but this experiment uses no postselection.

## Next practical experiments

- Transpile best staged and full-only circuit with several calibrated
  layouts and equal precision to measure full native 2-qubit counts,
  weighted error proxy, depth and qubit footprint. Avoid QPU submissions
  until circuit depth and fidelity appear feasible.
- Optimize partial-oracle comparator in exact ANF and exploit public
  factor bit widths without leaking target factors into state preparation.
- Evaluate staged scheduling at fixed **weighted native gate budget**,
  not merely fixed full-oracle count.
- Extend to blinded composites and compare optimized classical search
  using exactly the same modulo constraints; report scaling with bit size.
