# QRR conditioned-coherence factor recovery: integrated development roadmap

**Research objective:** First-final-measurement recovery of unknown factors
through arithmetic-conditioned coherence, overlap/carry stitching, and
cost-accounted amplitude amplification; move from small gate-level proof to
larger classical amplitude simulations and finally carefully justified
hardware-native validation. **Not yet a factoring speedup.**

This roadmap deliberately RETAINS every requested architectural component.
Do not replace one component with another or conflate simulated arithmetic
scalability with scalable coherent quantum execution.

## 1. Structured starting-state encoding (retain)

Start from public input N and advertised factor-width/range bounds, using
odd parity, register width, public modular residues and any legitimately
known bits. Compare uniform states with publicly constrained p states.
Do NOT supply hidden factors or derive initial bits from the answer.
Audit state-preparation gates and success bias.

## 2. Conditional factor-register transformer (under construction)

For superposed odd p, coherently construct a q register consistent with
N mod 2^k using the reversible triangular product-bit recurrence.
Each step uses X/CNOT/CCX/multi-control logic, then uncomputes its
scratch carry ancilla while retaining entanglement of p and q.
Initial gate-level implementation:
`hardware/qrr_coherent_carry_conditioned_factors.py`.
At its current w=4..5 widths, this implementation is an exact
*exponentially synthesized ANF proof of concept*. It is NOT scalable
quantum arithmetic. Replace high-degree truth-table ANF with polynomial
ripple/carry or Montgomery-style reversible arithmetic.

## 3. Carry and boundary stitching (retain)

Overlapping arithmetic windows, cross-column partial products, incoming
multi-bit carries and boundary consistency must be exact.
`hardware/qrr_16bit_nested_boundary_stitching_sim.py` validated
16-bit math for two products; did NOT build reversible gate arrays or
physical resets.

Extend to executable reversible carry-state transitions and test that
overlap and uncomputation preserve the original factor superposition.
Never measure candidate-correlated carry boundary qubits prematurely.

## 4. Global subset entanglement and conditional transformers (retain)

Test transformations coupling different p/q/carry subsets, measuring
entanglement/phase-witness controls and final-factor success; compare
independent register initialization against arithmetic-entangled
preparation on same public targets. Entanglement alone is NOT an
amplitude-selection algorithm.

## 5. Amplitude amplification (retain)

Compare (a) full product Grover, (b) two-stage low-product preselection,
(c) sequential windows/global diffuser, and (d) hierarchical
boundary-conditioned amplification. Count all compute/phase/uncompute
and prior-state reflection preparation recursively. The 16-bit
hierarchical statevector audit revealed expensive recursive reflection;
seek incremental, reusable, shallow conditional oracle/reflection.
One final factor measurement without postselection is the success
metric. At least 99% remains a TARGET, not current hardware capability.

## 6. Recycled quantum arithmetic scratch (retain)

Demonstrate reversible scratch cleanup (unitary uncompute) first.
Add safe mid-circuit measurement/reset/conditional reuse only when
coherent correlations on unmeasured factor qubits remain intact.
Explicitly count MCM time, reset infidelity, feed-forward and number
of peak simultaneously active qubits. Qubit recycling is not equivalent
to destructively measuring useful carry information.

## 7. QRR topology-aware native circuit optimization (retain)

Search actual IBM/backend coupling graphs and per-qubit CZ/measurement
calibrations, transpiler seeds, logical interaction hotspots and
physical layouts. Compare full native entangling gate counts, durations,
depth, error proxies, and measured physical controls. Previous
optimized N209 CHSH physical run S=2.350 vs independent baseline
S=2.493 DID NOT demonstrate coherence improvement.
Only submit QPU work if native resource/fidelity preflight is viable.

## 8. Scaling and blinded validation (retain)

Progressively test 4/5-bit exact gate circuits, 8-bit factors (16-bit
products), 16/32-bit arithmetic windows, then larger stitched targets.
Record which stages are actual reversible gate arrays, exact
statevector math, CPU integer arithmetic, and physical quantum
measurements; never imply that CPU 4096-bit modular inversion proves
4096-bit quantum execution.
Random/blind targets must not be given correct factor values in
oracle, initialization or compilation. Use correctness checks only
*after* measurement.

## 9. Fair baselines and reporting (retain)

At each size report:
- success probability of FIRST final factor readout, without
  discarded/rejected shots hidden;
- total expected executions and total coherent oracle calls;
- peak logical/physical qubits; scratch lifetime and reused bits;
- logical CCX/MCX plus decomposition to native CZ/2-qubit count,
  entangling depth and duration, and target hardware error estimates;
- exact full integer multiplication verification and false-hit rate;
- classical modular inverse, divmod, exact constraint enumeration and
  established factoring algorithms; and
- any claims bounded to specific problem sizes and numerical evidence.

The key question is NOT whether arithmetic-conditioning correlations
exist (already observed physically for partial product), but whether
the complete architecture delivers lower end-to-end resources than
optimized classical computation or standard quantum amplification
when all gates, state preparation and rejected outcomes count.

## Current active and prior experiments

- Arithmetic-conditioned Bell/CHSH IBM physical N143/N209 results,
  deliberate separable control.
- Full-factor Grover and two-stage low-bit/full-product oracle tests.
- 16-bit exact carry-overlap nested-amplification audit.
- 64..4096-bit CPU known-factor modular reconstruction audit.
- New gate-level conditioned q(p) preparation CI:
  `.github/workflows/qrr_coherent_carry_conditioned_factors.yml`.

**Do not drop any of these components in subsequent iterations.**
