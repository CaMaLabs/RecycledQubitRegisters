# IBM Fez N143/t2 ANF-optimized quantum conditional projection

Date: 2026-12-22 UTC. Open Plan verified at submission; workflow success.
GitHub Actions: https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/50958525972
IBM hardware job: `dckuducs3rfc73bcs0v0`.
Three arms, 512 shots each, 1,536 total shots.

## Physical native ISA cost versus generic reversible ripple multiplier

| Arm | Original ripple CZ | Optimized ANF CZ | Optimized depth |
|---|---:|---:|---:|
| Z readout | 47 | 4 | 11 |
| Coherent inverse-Bell | 48 | 8 | 23 |
| Dephased inverse-Bell | 48 | 8 | 23 |

The ANF code was exhaustively tested on all candidate odd factor pairs
for both N143 and N209 and quantum simulated in all t=1,2,3 cases,
GitHub run https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/50958227316.

## Hardware results

| Arm | Accepted / all | Accepted histogram (pbit qbit) | Ideal conditional success | Herald errors |
|---|---:|---|---:|---:|
| Z | 61/512 | 00:6, 01:31, 10:21, 11:3 | 52/61 = 85.25% anticorrelation | 1 |
| Coherent inverse-Bell | 55/512 | 00:47, 01:2, 10:3, 11:3 | 47/55 = **85.45%** | 2 |
| Deliberately dephased | 60/512 | 00:27, 01:7, 10:24, 11:2 | 27/60 = **45.0%** | 1 |

Recorded conditioning is on measured low 3 product bits and measured
one lower factor bit (partial arithmetic constraint). Accepted sample
sizes are modest and selection probability is about 1/8 by design.

## Matched comparison to original ripple hardware test

Original N143/t2 job `dckuat4s3rfc73bcrsfg`, 256 shots per arm,
48 CZ in coherent branch: coherent 11/22=50.0%, dephased 4/20=20.0%.

Optimized N143/t2, 512 shots per arm, 8 CZ: coherent 47/55=85.45%,
dephased 27/60=45.0%. The circuits have the same logical ideal arithmetic
constraints but are not a rigorously interleaved randomized calibration,
and the shot counts differ. The improvement is consistent with substantial
physical-gate-noise reduction.

## Conclusions

This is direct evidence from actual IBM Fez hardware for a conditional
coherent two-bit quantum subsystem after measuring three low product bits
in a small fixed-width algebraic arithmetic state. It is **not** an
entanglement certification without further independent measurement bases
or a factoring speedup. Do not confuse arithmetic-state correlation with
recovering actual factors of the full integer N from the full multiplication.
The exact ANF low-bit identity is classically efficient, so the data do not
show quantum computational advantage.

Next: repeat optimized protocol for N209/t2 (independent parity/tensor register
width), then optimize t3 native CZ and test noise/readout calibration before
raising product measurement width.
