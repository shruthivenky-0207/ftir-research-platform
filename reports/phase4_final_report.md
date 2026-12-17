# Phase 4 Final Report: Gold Preprocessing and Scientific QC

**Executed:** 2026-11-10, 07:30:50 – about 08:10 UTC (within the 90-minute limit). All processing was local; **no Databricks compute and no new cloud infrastructure**.

## Verdict

### PHASE 4 ENGINEERING COMPLETE, SCIENTIFIC REVIEW PENDING

**Engineering:** the preprocessing engine, QC, Gold store, lineage, idempotency and recovery are implemented and verified on real data. There are 57/57 automated tests, 10/10 Gold validation checks, and screening was profiled on all 3,056,640 spectra.

**Scientific defaults are not accepted:** the baseline method, the high-absorbance threshold, the water/matrix handling and background-pixel handling need laboratory decisions (see E).

**Approval-gated by design** (not failures):
- Creating the Gold tables in Databricks / Unity Catalog (needs a new Gold credential and location).
- The full 3.06M-spectrum backfill.

## A. Implementation status

**Completed:**
- **Verified Silver audit and full-population profile:** local, read-only, pinned to spectra@v5.
- **`src/ftir_platform/gold/` package:**
  - `spectral_qc` (validity, screening, documented rules)
  - `baseline` (none, AsLS, rubber-band)
  - `normalization` (none, L2, SNV, safe)
  - `grid_alignment` (native grid; no-extrapolation harmonizer)
  - `preprocessing` (staged engine, Savitzky–Golay validation, peak metrics)
  - `configuration` (canonical config hash, variants A–D)
  - `lineage`
  - `store` (Delta, idempotent MERGE, run tracking)
- **`src/ftir_platform/silver_reader.py`:** exact pinned-snapshot reader with a deletion-vector guard and credential refresh.
- **Pipelines (repo convention: `scripts/`):**
  - `gold_profile_silver.py` (resumable)
  - `gold_profile_summary.py`
  - `gold_build_pilot.py` (stratified, seeded)
  - `gold_benchmark.py`
  - `gold_run_preprocessing.py` (configuration-driven runner; refuses S3 without approval)
  - `gold_validate.py`
- **Tests:** `tests/gold/` (conftest, preprocessing, spectral_qc, scientific_validation, idempotency, failure_recovery).
- **Reports:** the six `reports/phase4_*.md` files, plus JSON evidence, JUnit XML and overlay figures.

**Partially completed:**
- **Gold Delta tables** exist and are validated **locally** (`data/gold/delta/`, delta-rs). They aren't yet in Unity Catalog.
- **Cross-environment numerical tolerance** is proposed (1e-6) but not tested.

**Blocked, pending approval or decisions:**
- UC Gold schema and credential.
- The full backfill.
- Scientific acceptance.

**Files modified:**
- `requirements.txt` (scipy, deltalake, matplotlib)
- `pyproject.toml` (lint scopes)
- `src/ftir_platform/gold/preprocessing.py`
- `README.md`, `CLAUDE.md`, and skills (documentation)

**Tests:** 57 passed, 0 failed, 0 skipped (`reports/phase4_test_results.xml`). The 20 required conditions are all PASS (`phase4_acceptance_results.md`); #10 passes against an *engineering* tolerance.

## B. Dataset accounting (MEASURED)

| Category (mutually exclusive) | Full Silver (screening) | Pilot (screening + processing) |
|---|---:|---:|
| Input spectra | 3,056,640 | 36,864 |
| ELIGIBLE | 2,820,041 | 27,110 |
| WARNING | 236,261 | 9,690 |
| EXCLUDED (broadband opaque) | 137 | 21 |
| INVALID (AB = 6.0 dead-pixel fill) | 201 | 43 |
| FAILED (processing) | not run | 0 |
| **Successfully processed** | **not run (approval-gated)** | **36,800** |

Sample 261005 contributes **0** spectra to Silver. It's excluded by policy (guard tested).

## C. Scientific findings

- **Baseline:**
  - AsLS (λ=1e6, p=0.001) flattens best (residual 0.029 AU) but removes part of the broad 3400 cm⁻¹ band and leaves a step at 1200–1250 cm⁻¹.
  - Rubber-band preserves peaks and broad bands better (0.71 vs 1.50 lost per spectrum) and is 2.6× slower.
  - Neither is "optimal"; the choice depends on the lab's intent for the O–H band.
- **Smoothing:** SG(7,2) **rejected**. It loses about 10.5 peaks per spectrum (window 22 cm⁻¹ against 8 cm⁻¹ resolution). Off by default.
- **Normalization:**
  - L2 and SNV are equivalent for peak metrics, and both amplify noise on near-empty background pixels.
  - Zero-norm / constant inputs are handled safely.
- **Peak preservation (`C_asls_l2`):** clear-peak loss 0.78%; median relative-prominence change 1.1%. The shift metric is bounded by the matching window.
- **High absorbance (6.57% > 2.5 AU):**
  - It's narrow peak tops (median 2 of 882 points), not opaque pixels.
  - 89% peak at 3100–3700 cm⁻¹ (O–H) with a ~1640 cm⁻¹ companion, consistent with water or a hydrated matrix.
  - Only 16% look like a noisy detector floor.
  - The result is very sensitive to the threshold (29.1% at 2.0, 0.25% at 3.0).
- **Rule corrections made from evidence:** the water-vapour flag is disabled. Both candidate rules mis-fired, flagging 53% and 95% of spectra; a vapour reference is needed.
- **Data issue found:** 201 dead pixels store AB = 6.0. They're correctly INVALID.

**Polymer identification accuracy: not assessed.** There's no reference library.

## D. Data engineering findings

- **Delta (local):** schema-enforced, business-keyed MERGE.
  - Identical rerun: **0 new rows**.
  - Crash after 2 chunks, then resume: **bitwise identical** to an uninterrupted run.
  - A FAILED run never counts as committed coverage.
  - A new config is stored as a new version, and history is preserved.
- **Lineage:** each Gold row carries spectrum_id, source_sha256, bronze_path / URI, pixel, sample / region, Silver versions, Drive id and S3 version. **0 gaps.**
- **Throughput (measured):** 1,775 spectra/s per process. Memory 2.6 GB per process. Storage about 3.6 KB per processed spectrum.
- **Projection (extrapolated):** about 29 core-minutes and about 11 GB per configuration for the full Silver. See `phase4_cost_assessment.md` for the execution options and costs.
- **Spend:** no Databricks runs (verified). About $1 of estimated S3 egress for local reads.

## E. Unresolved dependencies

1. **Sample 261005:** no usable absorbance (cube-only, single reference). Original `.0` files are needed from the lab.
2. **Polymer reference library:** same instrument and mode. Required for Phase 5 and for scientific acceptance of the preprocessing.
3. **Researcher approval of preprocessing choices:**
   - baseline method (O–H band intent)
   - high-AB threshold
   - substrate edge (1199–1250 cm⁻¹)
   - background-pixel handling
   - water-vapour reference
4. **Cloud approval:** UC Gold credential and location for `qsd-ftir-gold`, and a full-backfill execution option. **Databricks billing status is still unverified.**
5. **Credentials:** the long-lived access key on IAM user `Shruthi` still needs manual deactivation by the owner. The command is in `reports/phase3_security_followups.md`.

## Commands

```bash
.venv/bin/pytest -q -m "not cloud"                                   # unit + real-data tests (offline)
.venv/bin/python scripts/gold_profile_silver.py && .venv/bin/python scripts/gold_profile_summary.py   # full profile
.venv/bin/python scripts/gold_build_pilot.py                         # stratified real-data pilot
.venv/bin/python scripts/gold_benchmark.py                           # variant comparison + overlays
.venv/bin/python scripts/gold_run_preprocessing.py --input data/gold/pilot_silver.parquet --variant C_asls_l2   # pilot Gold run
.venv/bin/python scripts/gold_validate.py                            # Gold vs Silver validation
# Production Gold job: NOT runnable until approved (runner refuses s3:// stores; UC Gold objects don't exist yet)
```
