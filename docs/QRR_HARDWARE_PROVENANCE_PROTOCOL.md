# QRR physical-hardware provenance protocol

Every new hardware experiment should archive a live backend calibration snapshot, timestamp, compiled circuit files and their SHA-256 hashes, logical-to-physical assignment, job ID, raw shot counts, ideal reference, execution options and measured usage. Apply `hardware/qrr_hardware_provenance.py` at compilation and snapshot again immediately before each guarded submission. The empirical Fez reference is `results/real_qpu/calibration/fez_empirical_2026-12-24Z.json`; it is historical, not a current device calibration.

Record generic co-submitted control circuits when applicable. Calibration data must not be used as a guarantee of operational circuit fidelity. Distinguish logical depth, physical gate count, elapsed time, and observed hardware success. No post-selection unless explicitly reported; no simulator substitutions. Open Plan verification immediately before every submission, explicit caps, no automatic retries of ambiguous submissions.

This protocol is introduced on the experimental branch; it is not retroactively applied to older workflows. Preserve original receipts and calibration files without rewriting historical data. Compare DD off/on using identical precompiled circuits; the Runtime may insert scheduling-dependent pulses, which are not represented by the original submitted QPY hashes.
