# IBM Fez real-QPU result: N=143 conditional arithmetic projection

**Execution**: December 21, 2026 Pacific / 2026-12-22 UTC.
**Workflow run**: https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/50955997122
**IBM Fez hardware job**: `dcku63kf4m3s73cgpko0`.
**Plan**: Open Plan, verified by fail-closed active instance guard immediately before SamplerV2 submission.
**Shots**: 256 per arm, three arms, 768 total circuit shots.
**Status**: GitHub workflow SUCCESS; hardware results received; no paid plan used.

## Native compilation (IBM Fez actual target)

| Arm | Logical qubits | Native depth | CZ | Mid-circuit conditional |
|---|---:|---:|---:|---|
| Z-basis control | 10 | 12 | 3 | Yes |
| Coherent inverse-Bell | 10 | 20 | 7 | Yes |
| Deliberately dephased inverse-Bell | 10 | 21 | 7 | Yes |

These are compiled physical-target circuit costs, not simulated performance.
Transpiled circuits report `isa_width=156` because the backend's full physical-qubit register is represented; only the logical circuit's 10 qubits are programmed.

## Hardware measurements

Public target N=143, arithmetic bit t=1; partial product `p*q mod 4`
measured, and surviving correlated factor bits assessed with an inverse-Bell
measurement. All shots conditioned on the recorded public partial-product
measurement (postselection isn't free).

| Arm | Accepted shots | Accepted fraction | Accepted histogram (p_bit,q_bit) | Ideal witness fraction |
|---|---:|---:|---|---:|
| Z-basis control | 130/256 | 50.78% | 00:8, 01:64, 10:56, 11:2 | 120/130 = 92.31% in anticorrelated outcomes |
| Coherent inverse-Bell | 124/256 | 48.44% | 00:110, 01:5, 11:9 | 110/124 = **88.71%** |
| Deliberately dephased inverse-Bell | 127/256 | 49.61% | 00:58, 01:9, 10:53, 11:7 | 58/127 = **45.67%** |

Reported conditional-herald inconsistency count: 0 in all arms.
The coherent/dephased ideal-outcome fraction difference is **43.04 percentage
points**. The contrast supports the presence of surviving coherent quantum
correlations under this circuit's intended model, but is *not* a standalone
loophole-free Bell inequality violation or a complete device-independent
entanglement certificate.

## Interpretation and next controls

- **Confirmed experimentally on IBM hardware**: the mid-circuit conditional
  arithmetic projection circuit runs and leaves quantum correlations that
  distinguish coherent and deliberately dephased measurement arms.
- **Not confirmed**: a speedup over classical factoring; success on a
  practical semiprime; full-product factor recovery; robust large-scale
  advantage. The t=1 constraint measures only `p*q mod 4`, an inexpensive
  arithmetic relation, and postselection accepts about half the attempts.
- Native 7 CZ gates for the coherent witness is promising hardware tractability,
  but deeper t=2/3 trials should undergo fresh native preflight and cost
  accounting.
- Statistical uncertainty/readout noise require multiple independent jobs
  and control calibrations before claiming a robust quantitative fidelity
  estimate. Results from a single hardware job may have correlated noise.
- Do **not** auto-submit further QPU jobs; evaluate t=2/t=3 preflight and
  optimize physical layout first.

### Reproducibility

Code: `hardware/qrr_ibm_conditional_projection_pilot.py`
Circuit builder: `hardware/qrr_scaled_partial_arithmetic_bell_n143_n209.py`
Fail-closed Open Plan check: `hardware/ibm_runtime_guard.py`
Manually reviewed first hardware trial: `.github/workflows/qrr_ibm_fez_n143_t1_authorized_trial.yml`

The one-off workflow is push-triggered only on its own workflow YAML path;
unrelated code pushes do not re-submit the real hardware trial.
