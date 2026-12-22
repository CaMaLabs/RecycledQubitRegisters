# Conditional arithmetic CHSH witness protocol for IBM Fez

**Target:** N=143 or N=209. Measure p*q mod8 and two lower factor bits,
then measure the still-coherent unresolved factor bits in four chosen bases.

**Public arithmetic encoding:** optimized ANF (exact for ALL odd inputs in
configured widths). No private factors encoded or factor-dependent gates.

**State preparation:** conditional target state has Bell-like parity:
- N143: (|01>+|10>)/sqrt2. Locally X the second target qubit.
- N209: (|00>+|11>)/sqrt2. No parity correction.

The low product register and lower candidate bits are measured BEFORE
choosing measurement-basis rotations. Keep shot costs of postselection
(ideal 1/8 acceptance) explicit in every result.

Settings: A0=Z, A1=X. B0=(Z+X)/sqrt2, B1=(Z-X)/sqrt2.
Correlator Eab=(n_equal-n_different)/(n_equal+n_different)
in postselected shots. CHSH S=E00+E01+E10-E11.
Classical local-hidden-variable bound 2; ideal pure Bell state 2*sqrt2.

This is a conditional coherence/entanglement witness, NOT device-independent
Bell nonlocality or a loophole-free experimental Bell test. Critical
assumptions include an independent herald measured before the choice of
basis, trustworthy QPU readouts and no measurement setting dependence in
the postselection. No efficient factoring claim.

## Simulated validation

GitHub run https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/50958971475

- N143: S=2.7388165308, naive counting-statistics SE=0.04615.
- N209: S=2.8156531889, naive SE=0.04387.
- Both pass exhaustive exact ANF low-product arithmetic and four-setting
  mid-circuit measurement tests with zero ideal-simulator herald mismatches.

## Actual IBM Fez compiled target

GitHub preflight:
https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/50959139352

For each of 4 settings:
- 4 native CZ gates, native depth 11.
- Exactly two dynamic classical conditionals.
- IBM Open Plan active-instance guard verified.
- No QPU submission in preflight.
- Hardware runner supports explicit Open Plan authorization only, max
  1024 shots per basis setting and 4 settings.

Code:
- `hardware/qrr_optimized_partial_projection_chsh.py`
- `hardware/qrr_ibm_fez_chsh_runner.py`
- `hardware/ibm_runtime_guard.py`

First physical N143 run has been launched via
https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/50959287177 .
Its observed S and device output must be read from the logs and reported
only after job completion. Do not claim any observed Bell violation before
the physical data arrive.
