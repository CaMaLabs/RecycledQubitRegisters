# QRR coherent carry-conditioned factor register: first gate-level results

Date: 2026-12-22 UTC. Completed passing GitHub Actions:
https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/51145934554

Source: `hardware/qrr_coherent_carry_conditioned_factors.py`
Master architecture/remaining components:
`docs/QRR_CONDITIONED_COHERENCE_INTEGRATED_ROADMAP.md`

## Implementation

- First factor p is prepared in uniform superposition over **all**
  odd 4-bit (N143) or 5-bit (N209) possibilities, including 1.
- Second factor q initially zero; the circuit does not preload any
  unknown factors. Using public N and algebraic normal form (ANF)
  product-bit identities, it computes q=N*p^{-1} mod 2^w
  coherently and reversibly, one bit at a time.
- A single reusable scratch ancilla holds local Boolean carry functions,
  which are coherently uncomputed after each bit of q is constructed.
  This is CLEAN UNITARY SCRATCH REUSE, not measured/reset quantum
  qubit recycling. Physical mid-circuit reset/reuse still needs testing.
- The state becomes an entangled arithmetic-conditioned p/q state.
- A reversible **high-product** ANF oracle checks all remaining
  high bits of p*q against public N. Since low bits are guaranteed,
  this is an exact full-product predicate over the prepared state.
- Standard Grover reflection about the **prepared** starting state
  is built as `A inverse -> reflect about zero -> A`; its full cost
  is charged. One final readout of both factor registers, with no
  postselection or thrown-out shots.
- These are actual Qiskit/Aer gate-level circuits, unlike the
  previous purely algebraic 16-bit statevector stitching benchmark.

## Observed validated results

Each row uses 512 noiseless Aer simulator shots.

| N | Factor width | Amplification rounds | Successful exact factor readouts | Observed rate | Exact ideal rate | Logical qubits | Logical depth | MCX | CCX |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 143 | 4 | 0 | 126/512 | 24.609% | 25% | 12 | 19 | 0 | 8 |
| 143 | 4 | 1 | 512/512 | 100% | 100% | 12 | 176 | 106 | 38 |
| 209 | 5 | 0 | 58/512 | 11.328% | 12.5% | 15 | 54 | 24 | 16 |
| 209 | 5 | 1 | 389/512 | 75.977% | 78.125% | 15 | 741 | 628 | 70 |

All measured pairs passed the low-product modulo check. Correct
pairs read out were (11,13)/(13,11) and (11,19)/(19,11).
The independent exact marked-count model predicts standard Grover
probabilities from 2/8 and 2/16 prepared candidate choices.
So the 100% and 78.125% are NOT novel new quantum-complexity bounds:
the low-bit conditioned preparation reduced candidate dimension,
then ordinary reflection amplification concentrated the marked set.

## Important limitations

**This is not evidence of factoring advantage over optimized classical
computation, nor of physical scalability.**

The direct ANF synthesizer uses exponential truth-table synthesis as
register width grows. At w5, the single-round **15-qubit** circuit
already has 628 logical multi-controlled-X gates and depth 741
before native decomposition and routing. That is much too costly to
identify as hardware-ready. The 12-qubit N143 w4 example also needs
106 MCX and depth 176 for its 100% ideal measurement.

The second factor is mathematically determined by modular arithmetic,
which a classical machine computes efficiently. The coherent
conditional construction transfers a classical arithmetic constraint
into entangled quantum amplitudes but, by itself, does not beat
classical factor candidate generation or division.

The process uses full high-product verification, not a gate-free
measurement of unknowns. General use may need larger q ranges and
independently verified widths.

## Preserve all proposed next stages

1. Starting-state improvements using ONLY public constraints (do not
   hardcode factor bits).
2. Cheap reversible carry transformations and arithmetic subset
   entangling gates, eliminating exponential ANF growth.
3. Overlapping bit windows with *actual* reversible carry-boundary
   consistency circuits.
4. Shallow local/conditional amplitude amplification without
   recursively paying repeated old preparation stages.
5. Safe uncomputation, *true* mid-circuit reset/recycling only when it
   preserves candidate-state coherence.
6. QRR calibration-aware topology mapping, native CZ/2-qubit depth,
   duration and realistic error budgets.
7. Progressive 8-, 16-, 32-bit product simulations and proper
   blinded trials; 4096-bit classical modular inverse does not mean
   a 4096-bit quantum device was simulated.
8. Fair optimal classical and quantum baselines, expected complete
   execution cost and at least 99% first-readout probability as
   a TARGET, not a demonstrated general capability.

Continue the integrated roadmap at
`docs/QRR_CONDITIONED_COHERENCE_INTEGRATED_ROADMAP.md`.
