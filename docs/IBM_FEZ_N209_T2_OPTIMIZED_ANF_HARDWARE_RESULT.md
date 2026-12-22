# IBM Fez N209/t2 ANF-optimized conditional quantum state projection replication

Date: 2026-12-22 UTC. Real IBM Fez Open Plan hardware, verified immediately before submission. Three circuits, 512 shots each.
GitHub run: https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/50958686603
IBM Quantum job: `dckuehe3bgfs73dqvs7g`.

## Native hardware resources

| Arm | CZ | Native depth | Logical qubits |
|---|---:|---:|---:|
| Z-basis correlation | 4 | 11 | 12 |
| Coherent inverse-Bell | 8 | 23 | 12 |
| Deliberately dephased inverse-Bell | 8 | 23 | 12 |

Before ANF, Fez preflight for N209/t2 had 41,51,48 native CZ gates in
Z, coherent and dephased arms; the new equivalent low-product arithmetic
representation uses 4,8,8 gates respectively.

## Real QPU measurements

| Arm | Accepted shots / 512 | Accepted high-bit histogram | Ideal conditional fraction | Herald errors |
|---|---:|---|---:|---:|
| Z-basis | 66 | 00:37, 11:25, 01:4 | 62/66 = **93.94%** expected correlated | 0 |
| Coherent inverse Bell | 65 | 00:55, 01:3, 10:5, 11:2 | 55/65 = **84.62%** | 3 |
| Dephased inverse Bell | 71 | 00:39, 01:1, 10:28, 11:3 | 39/71 = **54.93%** | 1 |

The target register reflects two factor bits conditioned on measured
`p*q mod 8` and measured lower factor bits; no complete N=209
factorization is executed in the QPU experiment.

## Matched replicability

N143/t2 optimized hardware run:
https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/50958525972
coherent 47/55=85.45%; dephased 27/60=45.00%.

N209/t2 optimized coherent 55/65=84.62%; dephased 39/71=54.93%.

Descriptive pooled fraction (across two independently run settings,
not randomized as one simultaneous trial):
- coherent: **102/120 = 85.0%**, Wilson 95% CI ~77.5–90.3%
- deliberately dephased: **66/131 = 50.4%**, Wilson 95% CI ~41.9–58.8%

The coherent/dephased contrast replicates for two targets on actual
hardware. This supports retained quantum coherence of the conditioned
factor-bit subsystem in the low-bit arithmetic circuit. The measurement
is a coherence witness, not by itself a device-independent Bell violation.
Readout/conditional errors, non-independent hardware shots and separate
executions limit precise fidelity estimates.

**No quantum factoring speedup is demonstrated.** The underlying modulo-8
multiplication identity is classically cheap, and the circuit has not
computed the full public semiprime product or reduced overall factoring
complexity; postselection rates must be charged.

Recommended next steps: optimize t3's 4-product-bit representation (currently
~61 CZ for N143 and ~70 CZ for N209), test basis-independent coherence or
CHSH witness with proper controls, interleave arms on hardware, and compare
the exact arithmetic information gained per native entangling gate.
Avoid further deep t3 real-QPU submission until native CZ cost is lower.
