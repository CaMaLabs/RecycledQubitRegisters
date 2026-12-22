# IBM Fez N209 matched separable-state CHSH negative control

Date: 2026-12-22 UTC. Physical IBM Fez hardware, active Open Plan verified.
GitHub workflow: https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/50962004114
IBM hardware job: `dckuonhkg2os73emvl50`.
Four circuits, 1024 shots each. Each candidate is prepared using the SAME
exact ANF low-product arithmetic with product/lower-bit postselection as
the coherent CHSH experiment; an additional Z measurement of one of the
remaining target qubits deliberately dephases their joint state before
the final measurement bases.

| Setting | Accepted | Even parity | Odd parity | Correlation E | Herald errors |
|---|---:|---:|---:|---:|---:|
| 00 | 151 | 121 | 30 | +0.6026490 | 5 |
| 01 | 125 | 105 | 20 | +0.6800000 | 12 |
| 10 | 112 | 56 | 56 | 0.0000000 | 8 |
| 11 | 120 | 59 | 61 | -0.0166667 | 11 |

Total accepted=508/4096. Total herald mismatch shots=36.
Physical observed control S=1.2993156733 ± 0.1605543595
(naive independent binomial standard-error calculation; not including
systematic noise). Ideal separable control S=sqrt(2)≈1.414; matched
Qiskit Aer simulator gives S=1.40100294 at N209.

For same N209 arithmetic constraint, physical coherent CHSH run:
https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/50961551175
N209 coherent S=2.4925041287 ± 0.1354936946 (naive SE).
Observed coherent-vs-separable S difference=1.1931884554.
Propagated naive SE of difference ~0.2101, neglecting hardware
drift and correlations between different calibration epochs.

Interpretation:
- Conditioning on the same arithmetic measurement does NOT produce a
  CHSH value greater than 2 after deliberately destroying target-state
  coherence. This is a strong *matched negative control* supporting
  the state-coherence interpretation of the coherent run.
- The coherent N143 and N209 witness values exceed 2; N209 deliberately
  separable control is below 2. All were measured on physical IBM Fez
  hardware, not just simulated.
- These runs used separate settings/jobs, mid-circuit conditioning,
  acceptance counts differing per basis and hardware herald mismatches.
  Do not call them loophole-free or device-independent nonlocality tests.
  Count-based statistical uncertainties are preliminary, not error-budget
  corrected confidence intervals.
- **Novelty unverified:** Heralded entanglement, entanglement swapping,
  postselected CHSH witnesses, and arithmetic-constraint factoring
  circuits have existing literature. What could be distinct is a specific
  low-depth implementation or a provable algorithmic advantage, neither
  established here.
- **Factoring speedup not demonstrated**: circuit measures p*q mod8,
  not full N; its postselection and public-N-dependent lower-bit condition
  are cheap classically. No unknown factors were recovered from N.

Next experimental priorities: randomized/interleaved coherent+separable
measurement settings within matched hardware calibration windows, witness
conditioning bias checks, multi-basis state tomography, and a blind
full-factor-recovery demonstration with honest cost baseline.

Code: `hardware/qrr_chsh_matched_separable_control.py`,
`hardware/qrr_optimized_partial_projection_chsh.py`,
`hardware/qrr_ibm_fez_chsh_runner.py`.
