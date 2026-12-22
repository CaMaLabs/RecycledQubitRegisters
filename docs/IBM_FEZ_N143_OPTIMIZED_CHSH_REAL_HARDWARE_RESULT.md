# IBM Fez N143 optimized arithmetic-conditioned CHSH: first real-QPU result

Date: 2026-12-22 UTC (December 21, Pacific).
GitHub Actions workflow completed successfully:
https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/50959287177

IBM Quantum physical job: `dckugc4f4m3s73cgq48g`.
Physical backend: `ibm_fez`. Active Open Plan verification: TRUE.
Four circuits x 1024 shots = 4096 shots, with mid-circuit low-product and lower factor-bit measurements.
The four exact ANF arithmetic circuits each compiled to four native CZ gates and depth eleven in preflight:
https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/50959139352

## Raw conditional correlations

| Setting | Accepted | + parity | - parity | E | Herald mismatches |
|---|---:|---:|---:|---:|---:|
| 00 | 94 | 78 | 16 | +0.6595744681 | 10 |
| 01 | 111 | 90 | 21 | +0.6216216216 | 16 |
| 10 | 132 | 109 | 23 | +0.6515151515 | 11 |
| 11 | 120 | 25 | 95 | -0.5833333333 | 5 |

Sum accepted = 457 of 4096, 11.16%; nominal expected 12.5%.
Total reported herald mismatches: 42 of 4096.

CHSH = E00 + E01 + E10 - E11 = **2.5160445746**.
Independently evaluated ideal simulator:
S=2.7388165308 at N143 (8192 shots per setting).
Naive standard error propagated from binomial parity counts:
`sqrt(sum((1-Eab^2)/nab)) = 0.1462729696`.
Thus `(S-2)/SE = 3.52796` under independent-shot approximate counting assumptions.
Normal-approx 95% CI: [2.229, 2.803], but systematic hardware error
and basis-dependent postselection may dominate; do not treat that as a
complete experimental confidence interval or corrected significance.

## Interpretation and limitations

The **observed** postselected correlations exceed the local-realistic CHSH
bound of 2 using an arithmetic-constrained dynamic circuit on real IBM Fez.
This provides evidence supporting quantum entanglement of the unmeasured
two-qubit subsystem conditional on a partial-product arithmetic constraint.

It is **not** a loophole-free or device-independent Bell inequality violation:
settings were prepared as separate programs, acceptance was conditioned on
ancilla and factor-bit readouts, there are herald mismatches, and calibration,
randomization, independence and timing assumptions require more study.

The circuit encodes `p*q mod8` rather than computing or measuring the full
semiprime product. The measurement is a small conditional-entanglement
witness, NOT a factoring speedup or a demonstration of actual full
semiprime factor recovery.

## Next experiment

1. Interleave and randomize four hardware measurement settings over
   multiple small Open Plan jobs with fresh backend calibration receipts.
2. Stratify conditional measurement errors: accepted using measured bits,
   versus accepted using hardware herald bits. Guard against setting-
   dependent acceptance and quantify systematic bias.
3. Run the same CHSH circuit for N209 as an independent target replication.
4. Compare to a deliberately separable two-qubit control with identical
   measurement and postselection circuits, and add at least one further
   witness basis to rule out common-mode readout artifacts.
5. Evaluate information gained per native CZ gate and real successful
   factor discovery probability; no speedup claims until full-cost
   accounting.

Code: `hardware/qrr_optimized_partial_projection_chsh.py` and
`hardware/qrr_ibm_fez_chsh_runner.py`.
