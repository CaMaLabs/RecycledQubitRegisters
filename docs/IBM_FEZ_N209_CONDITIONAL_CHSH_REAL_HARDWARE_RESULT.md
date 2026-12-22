# IBM Fez conditional arithmetic CHSH independent N209 replication

Date: 2026-12-22 UTC. Real IBM Fez Open Plan job `dckun91kg2os73emvjg0`.
GitHub Actions: https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/50961551175
Four settings, 1024 shots each, 4096 total. Reversible 3-bit ANF product computation conditioned on public N=209 and measured lower factor bits. Each compiled setting was 4 CZ gates, depth 11. Open Plan guard verified.

| Setting | Accepted | Even parity | Odd parity | E | Herald errors |
|---|---:|---:|---:|---:|---:|
| 00 | 135 | 111 | 24 | +0.6444444 | 4 |
| 01 | 124 | 99 | 25 | +0.5967742 | 6 |
| 10 | 126 | 109 | 17 | +0.7301587 | 1 |
| 11 | 142 | 34 | 108 | -0.5211268 | 10 |

CHSH S=2.4925041287, naive independent binomial standard error=0.1354936946.
Approximate z=(S-2)/SE=3.63488596. Accepted=527/4096=12.866%;
herald mismatches=21/4096. Standard-error calculation does not include
hardware drift, readout bias, conditioning effects or independent-run
uncertainty.

N143 previous physical result:
https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/50959287177
S=2.5160445746 ± 0.1462729696 with 457 accepted shots and
42 herald mismatches.

The measured CHSH correlations exceed the classical local bound in both
configurations under the conditional protocol. The results are *not* a
loophole-free Bell experiment or device-independent certificate: circuits
were run in separate basis-setting programs; outcomes are postselected
on mid-circuit measured arithmetic conditions; independent randomized
setting choices and systematic calibration have not been established.

**Critically**, all experiments compute only p*q modulo 8, not the
entire public N product and not an actual N143/N209 quantum factorization.
These small circuits provide an arithmetic-conditioned entanglement witness,
not a factoring speedup. A matched intentionally separable-state control
and randomized/interleaved basis settings are next priorities.
