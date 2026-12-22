# Conditional quantum state projection: reconstructed design (2026-12-21)

## Provenance and epistemic status

The original Ubuntu desktop ChatGPT draft was overwritten and could not be
recovered byte-for-byte. This is a **new, independently reconstructed**
implementation of the user's original hypothesis, not a claim that lost text
was restored. An older conversation referenced a prepared `qudit_factor.py`
archive and related multiplication/division constraint experiments, but the
original archive bytes were unavailable.

## Hypothesis

Prepare an entangled arithmetic state rather than independent candidate
registers:

```text
|Psi> = (1/sqrt(M)) sum_{p,q allowed} |p>|q>|p*q>
```

Measuring the product register and obtaining public target `N` causes a
**physical conditional projection** onto

```text
|Psi_N> = (1/sqrt(K)) sum_{p*q=N} |p>|q>|N>
```

where K is the number of allowed ordered factor pairs. Measuring the still
correlated p and q registers after the product measurement reveals factors
in the accepted branch.

This is not equivalent to preparing independent quantum candidates and
applying classical filtering after they have all been measured. The
entanglement/collapse happens when the product register is measured.
The herald and factor readouts are separate measurements **in the same
dynamic circuit**.

## Implementation

`hardware/qrr_midcircuit_entangled_product_projection.py`

- `ops_for` and `apply_mult` reuse QRR's existing genuine reversible
  public multiplication gate construction.
- The factors are unknown odd bit strings; no private factor values are used.
- Measurement order: product, conditioned herald, factor registers.
- Qiskit `if_test((product_classical_register, N))` marks the accepted branch.
- Postselection conditions on both the product measurement equal to N and
  matching in-circuit herald; check full public multiplication for each shot.
- Exact ideal success probability is K/M. Do **not** treat postselection
  as free or claim polynomial factoring. No actual QPU submission.
- For N=143, the prepared candidate factors include 11*13 and 13*11.
- For N=209, unequal factor widths include 11*19 but not 19*11;
  this asymmetry is a deliberate candidate-domain limitation, not a proof
  of only one ordered factorization.

## Run using RAM-backed storage on the space-constrained Ubuntu machine

```bash
source ~/ibm-6c2q-venv/bin/activate
mkdir -p /dev/shm/qrr-projection
for file in qrr_carry_conditioned_scaling_n143_n209.py qrr_midcircuit_entangled_product_projection.py; do
  curl -fL "https://raw.githubusercontent.com/CaMaLabs/RecycledQubitRegisters/main/hardware/$file" -o "/dev/shm/qrr-projection/$file" || exit 1
done
PYTHONDONTWRITEBYTECODE=1 python -u /dev/shm/qrr-projection/qrr_midcircuit_entangled_product_projection.py --n 35 --shots 4096 | tee /dev/shm/qrr-projection/n35.jsonl
```

For N=143 or N=209 replace `--n 35`. Note `/dev/shm` loses contents
on reboot; copy essential results to durable storage after resolving disk
capacity.

## Crucial scientific question

Can *adaptive, conditional and/or sequential measurement* preserve useful
correlations and increase the number of inferred unknown variables per
coherent gate, under realistic measurement noise and postselection
probabilities? N=35 state projection alone is a known quantum effect and
provides no classical factoring advantage. Compare the low postselection
yield, arithmetic-gate cost, qubit footprint, and the possibility of
conditioning on partial product/carry measurements while preserving the
remaining quantum correlations.

This design must not be silently replaced by independent-fragment Grover
filtering. The mid-circuit conditional projection is the essential idea.
