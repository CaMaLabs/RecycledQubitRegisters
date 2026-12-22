# IBM Fez N=209 conditional entanglement replication (two product bits)

**Date:** 2026-12-22 UTC  
**GitHub run:** https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/50957959326  
**IBM hardware job:** `dckuc5m3bgfs73dqvnv0`  
**Plan:** actively verified `open` at submission.  
**Shots:** 256 per arm, 3 arms, 768 total.
**All three QPU circuits returned results and workflow finished SUCCESS.**

| Arm | Accepted | Accepted histogram (p bit,q bit) | Correct witness | Herald mismatches |
|---|---:|---|---:|---:|
| Z control | 121/256 | 00=55, 01=4, 10=6, 11=56 | 111/121=91.74% correlated | 1 |
| Coherent inverse Bell | 131/256 | 00=114, 01=5, 10=8, 11=4 | **114/131=87.02%** | 3 |
| Dephased inverse Bell | 127/256 | 00=61, 01=2, 10=58, 11=6 | **61/127=48.03%** | 1 |

Physical native circuit resources:
- Z: 11 logical qubits, depth 12, 3 CZ.
- Coherent inverse Bell: 11 logical qubits, depth 20, 7 CZ.
- Dephased inverse Bell: 11 logical qubits, depth 21, 7 CZ.

The coherent vs dephased witness contrast (39 percentage points) replicates
the result previously observed for N143/t1 (88.71% versus 45.67%).
Both experiments are genuinely on IBM Fez dynamic quantum hardware with
mid-circuit measurement. They demonstrate distinguishable coherent quantum
correlations after partial-product measurement in this small construction.
They do NOT demonstrate efficient factoring, extraction of factors of 209
from measuring the full public product, device-independent entanglement
certification, or a computational speedup. The measured arithmetic relation
at t1 is only `p*q mod 4`, shared by many candidate pairs.

The immediately subsequent N143/t2 real hardware experiment showed that a
generic ripple implementation requires ~48 CZ and ~158 native depth, with
substantially degraded fidelity. Its full report is in
`docs/IBM_FEZ_N143_T2_PARTIAL_PROJECTION_HARDWARE_RESULT.md`.

The next investigation is optimizing the reversible encoding of low product
bits using algebraic normal form (ANF), exhaustively verifying it for all odd
inputs, then comparing ISA-native CZ costs and hardware measurements under
a matched postselection policy. This is a circuit-engineering optimization,
not proof of quantum advantage.
