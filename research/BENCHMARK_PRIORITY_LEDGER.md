# CaMaLabs benchmark and priority-claim ledger

Maintainer: Chase Lunsford / CaMaLabs. Started December 23, 2026 Pacific time.
Purpose: preserve reproducible benchmarks and separate project bests from externally substantiated priority claims. Update with source commit, workflow/QPU receipts, controls, metric definitions, negative results, prior art, and independent replication. A passing CI is not a positive scientific result by itself.

| ID | Track | Recorded result | Evidence level | Priority status |
|---|---|---|---|---|
| QRR-001 | Compiled N=35, base 2, order 12 | IBM Fez: 12→5 logical qubits; original wide/recycled CZ 331→175; later optimized recycled 160 CZ; replicated strict recovery 36/512 (7.03%) against 12/512 expected uniform | Real QPU; compiled orbit; matched comparisons | Provisional narrow priority candidate, not verified world first |
| CCI-001 | Conditional arithmetic coherence | N143 inverse-Bell coherent/dephased contrast 43.04 percentage points; conditional CHSH N143 2.516±0.146, N209 2.493±0.135 | Real QPU; partial-product heralding; postselected; separate settings; shot-noise-only uncertainties | Project benchmark; novelty review pending |
| CCI-002 | Toy factor selection | N143 512/512, N209 389/512 after one amplification round; 12 and 15 logical qubits, respectively | Noiseless Qiskit/Aer gate circuits; exponential ANF synthesis | Project benchmark only |
| GSC-001 | Generic reversible register workspace | 128-bit adder with 16-bit blocks: 127→23 scratch qubits; 758→1426 CCX; exact tested roundtrip | Sparse reversible gate-list simulation; comparison to internal monolithic baseline | Project benchmark only |
| GSC-002 | Repeated coherent arithmetic | 32-bit, eight dependent operations, 11 scratch versus 31 monolithic reuse; tested exact fidelity and clean ancillas | Ideal sparse gate simulation | Project benchmark only |
| GSC-003 | CCI toy stitched oracle | N143/N209/N59989 ideal probabilities 100%, 78.125%, 13.48%; phase-equivalent arithmetic; modeled state preparation/reflection | Toy gate-list/model hybrid | Project benchmark only |
| MF-001 | Coupled domain basis | 10-spin chain, dimension 64/1024, median case-specific ground-state fidelity above 99.9% across tested fields | Exact synthetic spin-model reference | Project benchmark; standard variational prior art |
| MF-002 | GSC + CCI-T partitioning | 118/120 lower variational energy errors vs fixed partition; 12-spin dimension 256/4096 median fidelity 99.75% ferromagnetic / 99.77% frustrated | Synthetic disordered 2D models; repeated numerical CI | Project benchmark; external matched comparison pending |
| MF-003 | Four-domain scalable residual | 24 spins, full dimension 16,777,216; projected dimension 256; residual without constructing full state; no accuracy convergence claim | Synthetic model, residual diagnostic only | Project benchmark; unresolved accuracy |
| MF-004 | Matrix-free basis enrichment | 16-spin weighted partitions at dimension 4096: fidelity 98.39–99.81%; 20/24-spin residuals reported without exact fidelity reference. No configuration met residual threshold | Synthetic numerical benchmarks | Project benchmark; unresolved convergence |

## Provisional priority candidate QRR-001

Narrow candidate: reported experimental recovery of order 12 for compiled N=35, base 2, on a gate-based superconducting processor using dynamic phase-register recycling.
Do not assert first factorization of 35, first dynamic Shor, largest factored number, or general Shor speedup. Prior literature and alternative structured instances exist. Repeat external search and independent validation before making a public priority claim.

## Receipts and prior work

- [QRR README and hardware summary](https://github.com/CaMaLabs/RecycledQubitRegisters/blob/main/README.md)
- [N35 novelty audit](https://github.com/CaMaLabs/RecycledQubitRegisters/blob/main/docs/N35_NOVELTY_AUDIT_2026-09-14.md)
- [N143 conditional QPU](https://github.com/CaMaLabs/RecycledQubitRegisters/blob/main/docs/IBM_FEZ_N143_CONDITIONAL_PROJECTION_REAL_HARDWARE_RESULT.md)
- [N209 CHSH QPU](https://github.com/CaMaLabs/RecycledQubitRegisters/blob/main/docs/IBM_FEZ_N209_CONDITIONAL_CHSH_REAL_HARDWARE_RESULT.md)
- [CCI gate-level result](https://github.com/CaMaLabs/RecycledQubitRegisters/blob/main/docs/QRR_COHERENT_CONDITIONAL_FACTOR_REGISTER_GATELEVEL_RESULT.md)
- [128-bit size sweep](https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/51492665014)
- [Workspace lifetime](https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/51490398064)
- [CCI GSC toy oracle](https://github.com/CaMaLabs/RecycledQubitRegisters/actions/runs/51494097895)
- [Spin correlated domains](https://github.com/CaMaLabs/MagnetForge/actions/runs/51490401395)
- [2D adaptive models](https://github.com/CaMaLabs/MagnetForge/actions/runs/51491353461)
- [Four-domain residuals](https://github.com/CaMaLabs/MagnetForge/actions/runs/51492683059)
- [Matrix-free enrichment](https://github.com/CaMaLabs/MagnetForge/actions/runs/51494116455)
- Amico et al. Phys Rev A 100, 012305 (2019): https://doi.org/10.1103/PhysRevA.100.012305
- Bagourd et al. arXiv:2512.15330v3: https://arxiv.org/abs/2512.15330
- dos Santos et al. Scientific Reports 16, 34537 (2026), structured moduli: https://doi.org/10.1038/s41598-026-69823-6
- Established 2D tensor network variational methods: https://doi.org/10.1103/PhysRevB.106.245102

## Required next validation
Independent literature audit for QRR-001; matched hardware replication and randomized settings for CCI-001; fair comparison to established tensor-network/variational solvers for MF-002; resource accounting and residual convergence for MF-003/004. Retain unfavorable results.
