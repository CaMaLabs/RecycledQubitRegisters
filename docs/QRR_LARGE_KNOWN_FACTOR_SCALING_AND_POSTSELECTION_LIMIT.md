# Scaling a known first factor: modular inverse vs full-product quantum postselection

Date: 2026-12-22 UTC.
Completed independent GitHub Actions run: https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/51127467717
Code: `hardware/qrr_large_known_factor_modular_reconstruction.py`

## Tested

Seven deterministic odd-factor products with nominal combined factor widths
64, 128, 256, 512, 1024, 2048, 4096 bits. These are arbitrary odd composites,
**not guaranteed semiprimes or prime factors**, and not RSA benchmark moduli.

The first odd factor `p` and product `N=p*q` are supplied; the algorithm
must reconstruct unknown `q` from `N` and `p` without embedding `q`.
It calculates inverse `p^{-1} mod 2^k` via Newton-doubling:
  x_(t+1) = x_t (2 - p*x_t) mod 2^(min(2t,k)),
and recovers `q = N*p^{-1} mod 2^k`.
This is the unique residue, not yet an exact factorization certificate.
It MUST verify that `p*q == N` with full integer multiplication and
that the recovered `q` is in the declared range. A neighboring nondivisible
target `N+2` must be rejected even when modular division has a residue.

All seven tests passed, including the negative nondivisor control,
with only classical computation and one ordinary `divmod` reference.

| Nominal product bits | Actual product bits | Unknown q bits | Newton steps | log10 preparations for exact full-product postselection |
|---:|---:|---:|---:|---:|
| 64 | 64 | 32 | 5 | 9.33 |
| 128 | 127 | 64 | 6 | 18.96 |
| 256 | 255 | 128 | 7 | 38.23 |
| 512 | 511 | 256 | 8 | 76.76 |
| 1024 | 1024 | 512 | 9 | 153.83 |
| 2048 | 2048 | 1024 | 10 | 307.95 |
| 4096 | 4096 | 2048 | 11 | 616.21 |

Newton *iteration count* grows logarithmically with bit width, but the
bit complexity of large multiplications within each step remains and
must be counted. No physical circuit depth or fidelity was measured.

## Exact quantum-preparation penalty

If known odd `p` is held fixed while `q` is an **equal-amplitude uniform
superposition over all odd k-bit register values**, there are 2^(k-1)
possible `q` values, one of which is the correct factor if `q < 2^k`.
With full-product measurement and postselection on exact N:

  P(accepted) = 2^(-(k-1)),
  E[preparations until accepted] = 2^(k-1).

Conditional on acceptance, `q` is uniquely determined. The conditional
readout gives the correct answer 100% in an ideal noiseless device, but
does not circumvent the vanishing probability of acceptance. For k=2048,
expected attempts are about 10^616.

If a circuit *computes* `q=N/p` deterministically instead of rejecting
uniform samples, it is functionally reversible arithmetic, for which
classical division already provides an efficient comparison. Simply
quantizing the reversible arithmetic does not itself demonstrate speedup.

## What is promising and what isn't

Promising as a QRR research subroutine: construct a **coherent reversible
modular inverse conditioned on a superposition of possible odd p values**,
so each p determines q modulo 2^k. This removes a freely guessed q
register, reducing candidate dimension before a full arithmetic equality
check. But this correlation is equally available to an efficient
classical solver, and a reversible quantum circuit may incur high gate,
ancilla, and uncomputation cost. Any speedup depends on a subsequent
efficient method of selecting a p with exact p*q=N.

Unpromising as a standalone factoring breakthrough: supplying a known
nontrivial factor of a public N. Classical division gets the remaining
factor immediately and deterministically, even for thousands of bits.
The value is as a possible component of a larger quantum algorithm, NOT
as a replacement for classical division.

## Follow-up benchmark proposal

1. Count reversible, decomposed Toffoli/T/CZ and ancilla costs of mapping
   superposed odd p -> candidate q modulo 2^k.
2. Restrict p by public length and sqrt(N) range, with exact N equality
   verification; no known solutions in the oracle.
3. Compare success per total circuit cost against classical modular inverse
   plus range enumeration and modern factoring algorithms.
4. Do not submit thousands-of-bit arithmetic to NISQ hardware based on
   this CPU-only scaling test; hardware scalability remains unproven.

**Claim boundary:** This result shows exact arithmetic identities scaling,
not quantum performance, a new factoring algorithm, or advantage over
classical computation.
