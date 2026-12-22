# Full-product readout, known-factor projection, and QRR topology search

Date: 2026-12-22 (UTC).
Simulated known-factor validation: https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/51011371192
Live IBM Fez topology/calibration preflight: https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/51011297160

## Physical interpretation

Full product measurement projects the candidate factor register onto pairs
satisfying `p*q == N`, provided reversible multiplication has correlated
candidate and product registers. If factor `a` is already known and fixed,
there is **one remaining factor** `q=N/a` in the accepted branch. In the
ideal conditional state, the unknown factor is then deterministic. This
does not imply algorithmic speedup: the probability of obtaining the
desired complete product must be charged, and classical `divmod(N,a)`
is already one highly efficient arithmetic operation.

In fact, for a unique selected `q` the post-measurement factor state is
a single computational basis state, NOT an entangled pair. The CHSH
experiments previously studied the *different* case in which multiple
factor pairs satisfy only a partial modular-product constraint, retaining
a coherent unresolved subsystem.

## Full-product mid-circuit recovery tests

The known factor 11 is encoded, and all odd candidates for the other
factor are placed in superposition. An exact ANF reversible multiplier
computes the ENTIRE product; product qubits are measured mid-circuit
before reading the unknown factor. No unknown factor is hardcoded.

| N | known a | conditional recovered q | successful accepted / 2048 | theoretical acceptance | logical depth | multi-controlled X gates |
|---|---:|---:|---:|---:|---:|---:|
| 143 | 11 | 13 | 252/252 | 1/8 | 66 | 52 |
| 209 | 11 | 19 | 131/131 | 1/16 | 134 | 117 |

All accepted measurement outcomes were valid. The initial preparation
success rate was 12.30% for N143 and 6.40% for N209, in line with the
theoretical 12.5% and 6.25%. Classical division recovers the same result
in ONE `divmod`, which is substantially cheaper on these examples.
These are **Aer simulator** results, not QPU executions.

A complete product measurement does not guarantee coherence preservation
or eliminate readout errors. Single simultaneous readout and sequential
compatible readouts are mathematically equivalent ideal projections under
appropriate no-leakage assumptions. Which performs better on hardware
depends on physical measurement/circuit scheduling, routing, idle time,
errors, crosstalk, and feed-forward.

## Topology and calibration optimization transferred from QRR

Reused QRR design philosophy of live backend coupling graph, calibrated
CZ/readout properties, seeded transpilation, and ranking native gate
burden plus error proxy. Source files include:
`hardware/ibm_shor35_layout_optimizer.py` and
`hardware/ibm_shor35_generic_direct_layout_optimizer.py`.

New `hardware/qrr_arithmetic_topology_layout_search.py` compiled the
four actual arithmetic-conditioned CHSH setting circuits for N143 and N209
using transpiler seeds 8776, 2026, 9401, 3141 at optimization levels 1/3.
No QPU jobs were submitted by topology compilation.

For all four settings in both targets, seed 8776 at optimization level 3
had the best calibrated error proxy. CZ remained four per circuit, depth
reduced 11 to 10. The heuristic proxy-success scores improved:
- N143 ~0.916 to ~0.954.
- N209 ~0.947 to ~0.953.

These are *heuristic ranking proxies*, NOT observed quantum-coherence
improvements or predicted actual CHSH S values. They do not quantify
measurement crosstalk or correlated two-qubit noise.
Updated `hardware/qrr_ibm_fez_chsh_runner.py` supports
`--layout-mode qrr-optimized`; default remains the baseline to preserve
matched comparison. Real hardware comparison should use identical inputs,
settings, shot counts and Open Plan guard.

## Critical next questions

1. Native-compile complete known-factor arithmetic and quantify the high
   full-product gate cost; compare against classical divmod at increasing
   widths. Current simulation does not support any quantum advantage claim.
2. Test QRR-optimized and baseline physical CHSH with matched calibration
   windows and randomized/interleaved settings to determine actual
   fidelity change, not just the proxy.
3. Test whether a *coherent* low-bit oracle combined with amplification
   reduces full-product multiplication cost without sacrificing correct
   factor probability, charging oracle, uncomputation, and postselection.
4. Do not confuse Bell/CHSH witness from partial constraint with uniquely
   constrained full-product factor recovery; they are distinct protocols.

No factoring speedup, new complexity bound or claim of novel arithmetic
entanglement was established by these tests.
