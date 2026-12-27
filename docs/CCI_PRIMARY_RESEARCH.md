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
