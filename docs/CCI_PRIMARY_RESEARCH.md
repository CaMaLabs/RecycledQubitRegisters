# Primary CCI research track

Designated working branch: `experiment/cci-winning-architecture-reintegration`.
Pinned architecture: progressive coherent arithmetic boundary predicates followed by
recursive reflections over the previously conditioned state, as implemented in
`hardware/qrr_cci_integrated_cost.py` (original simulation run 51242814295).
The 40,301 case is a required regression, not replaced by terminal rank-table
retention experiments.

Validated reintegration: runs 52062505448 and 52062704247. Reference success
0.9849109221249819 reproduced exactly; original estimated CNOT count 41,413,
relative-phase CABR 15,423. Complete sparse logical amplitudes and workspace
checked on four cases across five arms. Grouped wider results are not full native
hardware validation. Matched optimized Grover still wins expected CNOT cost.

Hardware track: `hardware/qrr_cci_winning_fez.py`. Compact direct-factor-coordinate
GSC is an exact invariant-subspace realization, with symbolic product predicates
and canonical coherent p/q restored before measurement. Bounded ANF synthesis has
potentially exponential classical complexity. Test complete matched sets only,
under existing Open Plan limits; record uncompacted circuit preflight separately.
Do not present a compact coordinate result as physical execution of the full
original accumulator. Report unconditional exact factor recovery, full compilation
costs, and calibration evidence. Rank/encoded retention remains an experimental
alternative, not the primary success metric.

Keep simulator-only and hardware results separate. Do not drop the original
regression or substitute a weaker Grover control; compare same candidate domain,
state preparation, arithmetic predicate synthesis and matched physical placement.

## Recursion-specific improvement (runs 52064922275, 52065081991)

Weighted carry-prefix decision-diagram preparation compresses the previous
conditioned state's reflection without changing its complex amplitudes. The
N=40301 pinned schedule uses 505 compiled CNOTs versus 927 recursive CNOTs,
98.491% ideal recovery, and 512.7367 expected CNOTs per success versus 694.5865
for optimal ordinary full-oracle Grover. N=46127 selected prefix reaches 99.7716%
with 1217 CNOTs. These are bounded simulation comparisons only; classical model
counting and amplitude synthesis are explicitly accounted as setup work. A Grover
algorithm seeded with the same weighted prefix preparation is mathematically
equivalent to the final CCI stage, so no exclusive or asymptotic advantage is
claimed. Width 9 and 10 did not beat the matched expected-cost control.

The nested carry annulus search uses only fixed pi phases and directly exploits
partial/full predicate nesting. The research priority is reflection compression,
then gate-native mapping, not replacing the pinned CCI architecture. Hardware
screen 52065355245 includes analytical exact-phase Grover; no paid runtime, no
submission unless the complete native control group fits limits and CCI's ideal
expected native two-qubit cost is lower than the exact-phase control.
