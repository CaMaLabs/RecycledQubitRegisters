# IBM Fez real-QPU scaling result: N=143, t=2, 3 product bits

**Date:** 2026-12-22 UTC  
**GitHub Actions:** https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/50957545507  
**IBM Quantum job:** `dckuat4s3rfc73bcrsfg`  
**Plan:** verified `open`; three dynamic circuits, 256 shots each.

## Physical compilation

From live N143/t2 preflight: Z-basis 47 CZ, depth 158; coherent inverse Bell 48 CZ, depth 158; deliberately dephased inverse Bell 48 CZ, depth 158. Logical qubits 11. Contrast earlier N143/t1 coherent witness: 7 CZ, depth 20.

## Raw hardware counts

| Arm | Postselected / 256 | Accepted target outcome histogram (p_bit q_bit) | Ideal-outcome fraction | Herald mismatches |
|---|---:|---|---:|---:|
| Z-basis | 32 | 00:2, 01:18, 10:11, 11:1 | 29/32 = 90.625% | 3 |
| Coherent inverse Bell | 22 | 00:11, 01:1, 10:8, 11:2 | 11/22 = 50.0% | 6 |
| Deliberately dephased | 20 | 00:4, 01:3, 10:10, 11:3 | 4/20 = 20.0% | 1 |

The ideal accepted fraction is 1/8=12.5%; observed fractions 12.5%, 8.59%, 7.81%.
These are **raw** physical measurement results. The success gap between coherent
and dephased arms is not a rigorous entanglement certificate and lacks strong
precision at these shot counts (only 22 and 20 accepted). A nonzero classical
herald discrepancy indicates hardware measurement/control noise.

## Interpretation

- Arithmetic bit correlations remain high in the Z arm (90.6%).
- The coherent Bell-inverse witness drops from 88.7% (N143/t1, seven CZ)
  to 50.0% (N143/t2, 48 CZ). There is no demonstration of high-fidelity
  entanglement through the deeper 3-bit constraint at this sample size.
- The dephased control is unexpectedly only 20.0% vs ideal 50%. Noise,
  physical layout and conditioning biases require characterization.
- Do not claim computational factoring speedup, or that t2 physical
  entanglement has been confirmed to high fidelity.

Next: compare compact N209/t1 hardware trial using the already successful
t1 architecture, improve native synthesis/layout and measure-readout
calibration before further high-CZ t2/t3 jobs. The t3 preflight used roughly
232–241 CZ gates for N209 and 228–238 for N143; it is not yet a suitable
low-noise hardware experiment.

### Reproducibility

Runner: `hardware/qrr_ibm_conditional_projection_pilot.py`.
Workflow: `.github/workflows/qrr_ibm_fez_n143_t2_trial.yml`.
No IBM credentials stored in the repo.
