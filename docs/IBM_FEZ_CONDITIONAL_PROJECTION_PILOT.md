# IBM Fez conditional arithmetic projection: hardware execution protocol

**Status:** code prepared and GitHub Aer CI, no IBM QPU job submitted.

## Aim

Test whether N=143/N=209 partial arithmetic measurement leaves a coherent
entangled two-bit factor subsystem that can be distinguished from a dephased
control *on actual IBM Fez hardware*. The circuit computes and measures
`p*q mod 2^(t+1)`, measures chosen low-factor bits, and then performs one
of three measurements on the unresolved high bits:
- `z`: computational basis; ideal correlated or anticorrelated bit pairs.
- `bell_inverse`: inverse Bell transform; ideal `00` outcome.
- `dephased_inverse`: destroy coherence before inverse transform; ideal
  ~50% `00` and ~50% `10`.

No factors appear in gate construction. This does not establish efficient
factoring and is distinct from Grover search. Conditioning can become rare.

## Safety and scope

- **No credential included or stored in GitHub.**
- **No hardware access at all** with `--mode aer`.
- `--mode ibm-preflight` reads locally configured IBM credentials, contacts
  IBM Fez to obtain the current target, transpiles to native ISA, verifies
  the active instance is the **Open Plan**, and outputs measured gate resources
  **without submitting a job**.
- `--mode ibm-submit` refuses to run unless
  `ALLOW_QPU_SUBMISSION=true`; an Open Plan guard is rechecked directly
  before the Sampler run. Maximum 1,024 shots per circuit and 6 circuits.
  This consumes free Open Plan allocation when enabled; never run it
  without authorization and reviewing native circuit cost.
- IBM account may not provide a backend named `ibm_fez` or enough free
  allocation; the script fails instead of using a paid instance.
- Results are printed as newline JSON. Preserve the captured logs before
  reboot if using RAM-backed temporary storage.

## Run from space-constrained Ubuntu without Git fetch

Assumes your existing `~/ibm-6c2q-venv` environment has Qiskit,
qiskit-aer and qiskit-ibm-runtime and saved IBM Quantum credentials.

```bash
source ~/ibm-6c2q-venv/bin/activate
mkdir -p /dev/shm/qrr-ibm
for name in \
  qrr_carry_conditioned_scaling_n143_n209.py \
  qrr_scaled_partial_arithmetic_bell_n143_n209.py \
  ibm_runtime_guard.py \
  qrr_ibm_conditional_projection_pilot.py
do
  curl -fsSL "https://raw.githubusercontent.com/CaMaLabs/RecycledQubitRegisters/main/hardware/$name" -o "/dev/shm/qrr-ibm/$name" || exit 1
done

export PYTHONDONTWRITEBYTECODE=1
python -u /dev/shm/qrr-ibm/qrr_ibm_conditional_projection_pilot.py \
  --mode aer --n 143 --t 1 --shots 512 | tee /dev/shm/qrr-ibm/aer.jsonl

# Live target native compilation, NO QPU job:
python -u /dev/shm/qrr-ibm/qrr_ibm_conditional_projection_pilot.py \
  --mode ibm-preflight --n 143 --t 1 --shots 256 \
  | tee /dev/shm/qrr-ibm/fez-preflight.jsonl
```

If preflight reports excessive native depth/CZ gates, focus on the smallest
N143/t1 circuit or optimize the layout before submitting. Larger t reduces
postselection yield (ideal 1/2 at t1, 1/8 at t2, 1/32 at t3) and raises
arithmetic/control cost.

### Explicitly approved physical trial only

Once IBM-preflight succeeds and the user approves a real QPU run:

```bash
ALLOW_QPU_SUBMISSION=true PYTHONDONTWRITEBYTECODE=1 \
python -u /dev/shm/qrr-ibm/qrr_ibm_conditional_projection_pilot.py \
  --mode ibm-submit --n 143 --t 1 --shots 256 \
  --arms z bell_inverse dephased_inverse \
  | tee /dev/shm/qrr-ibm/fez-hardware-result.jsonl
```

This is **not** triggered automatically by GitHub Actions.
For an alternate target, explicitly pass `--backend <name>`, but the
Open Plan guard and dynamic ISA compatibility checks must still pass.

## Hardware interpretation

Decode each returned ClassicalRegister's shot-by-shot bitstrings; do not
flatten/assume register order. Condition on measured product and lower-bit
registrations. Report both unconditional acceptance rate and conditional
interference fidelity, plus noisy herald errors. Never demand zero errors
from real hardware. Compare coherent vs dephased control at the same backend,
and use enough accepted shots for a meaningful confidence interval.

Preregister the expected ideal outcome under noisy measurement:
`bell_inverse` should give a higher accepted-`00` frequency than the
`dephased_inverse` arm, which should approach 50%. This is NOT enough alone
to infer a quantum computational advantage, nor does it isolate errors
without an independent readout-calibration experiment.
