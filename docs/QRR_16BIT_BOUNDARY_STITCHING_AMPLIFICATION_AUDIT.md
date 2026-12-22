# QRR 16-bit exact boundary-stitching and hierarchical amplitude amplification

**Date:** 2026-12-22 UTC.
**Full GitHub Actions results:** https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/51142125380
**Implementation:** `hardware/qrr_16bit_nested_boundary_stitching_sim.py`
**Both targets passed** exact 16-bit carry and overlap audits and all 14 per-target amplification configurations.

## Question and implementation boundaries

Unknown odd 8-bit factors are prepared in an equal-amplitude 128 × 128
candidate state. Each product-bit window applies a Boolean predicate
computed from the EXACT factor product, with cross-window carries
explicitly validated against all 16,384 pairs. The windows overlap:

- [0,6), [4,10), [8,14), [12,16).

The final intersection identifies precisely the correct complete factor
pairs. Factors are used only for **post-experiment validation** and to
specify the public N. No secret factors are injected into the mark oracle.

An exact ideal **statevector amplitude** calculation compares two
algorithms: (a) global diffusion after each window predicate and
(b) nested reflection about the previously prepared stage's state.

Nested reflection about \(|\psi_{j-1}\rangle\) implements
\(R_{\psi_{j-1}}=A_{j-1}R_s A_{j-1}^{\dagger}\), so each occurrence
MUST pay for two previous preparation sequences in addition to the
uniform reflection. The code explicitly expands recursive counts for
each window oracle and diffusion. This prevents an artificially free
reflection and protects against hiding exponential recursion.

**Important limitations:** The phase oracle is an exact classically
enumerated multiplication predicate in the statevector, *not* a
synthesized reversible Qiskit multiplier. No QPU hardware or native
two-qubit gate compilation was run. Physical reusable ancilla/qubit
reset is NOT implemented; this tests the mathematics and optimistic
relative arithmetic burden only. Oracle-call counts are exact
recurrences for this nested-circuit construction, while the
schoolbook AND-term proxy is **not a quantum native gate count**.

## Boundary validation

| Public composite | Unknown factor pairs | Surviving pairs after windows 1/2/3/4 |
|---|---|---|
| 59,989 | (239,251), (251,239) | 512 → 30 → 6 → 2 |
| 58,483 | (233,251), (251,233) | 512 → 32 → 6 → 2 |

Every one of the 16,384 candidate factor pairs was checked in four
overlapping windows, including all lower-column contributions to the
incoming carries (65,536 column-carry checks per target). The
conjunction of all windows equals the exact full-product predicate.
Therefore there is no false-positive boundary stitching in this
16-bit mathematical model.

## Amplification results

For every row: ONE final factor measurement; no postselection.

| Target | Best tested sequential-global | Best tested nested boundary reflection | Nested recursive oracle calls | Standard full-product Grover first >=99% |
|---|---:|---:|---:|---:|
| 59,989 | 0.913% | 97.817% | 337 | 99.374% at 67 full calls |
| 58,483 | 0.902% | 99.807% | 337 | 99.374% at 67 full calls |

Best nested schedule for both targets is [4,2,2,1], i.e. four
amplification reflections at first window, two at each of the next
two windows, and one at the last. This makes later reflections
recursively invoke all earlier preparation operations. Even at 99.8%
first-readout probability, the cost is high.

The *optimistic* schoolbook partial-product term proxy is **8,212**
for the nested schedule versus **4,288** for full Grover at 67 rounds.
This proxy weights each phase oracle by the number of factor-bit pair
AND terms needed to calculate its product prefix, ignoring overhead
for reversible carry propagation, phase-comparison synthesis,
uncomputation, quantum routing, noise, and error correction.
Thus this proxy likely UNDERSTATES the true nested cost.

By comparison, the best tested simple global diffuser schedules
remain below 1% success; they do NOT successfully concentrate
the correct factors across stages.

The high success is mathematically real in the tested statevector;
the claimed gate cost benefit is NOT. The nested reflection
architecture has not beaten the standard full-product Grover
baseline in oracle-call count or this arithmetic-work proxy.

## Decision for next architecture

Instead of recursively reflecting about all previous preparation
circuits, construct a reusable, low-depth **incremental constraint
oracle** and test whether local, carry-aware subspace diffusion can
avoid recursive preparation costs. Any scheme must count both
forward and inverse oracle preparation, acceptance probability,
ancillas, and native CZ/T decomposition.

Alternative next direction: explicitly implement coherent rolling
carry-state and partial quotient mapping with arithmetic Hensel
lifting in a reversible circuit; compare against classical modular
factor reconstruction and 16-bit baseline. In particular, a carry
register cannot be destructively measured if it stores distinguishing
information about different coherent factor candidates.

**No hardware factoring advantage, no new complexity result, no
demonstration that large-factor stitching is physically feasible.**
