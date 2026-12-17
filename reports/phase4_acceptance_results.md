# Phase 4: Automated Acceptance Results

Command: `.venv/bin/pytest -q --junitxml=reports/phase4_test_results.xml`. Result on 2026-11-10 (~07:59 UTC): **57 passed, 0 failed, 0 skipped** (35 Gold tests, 16 Phase 1–3 offline tests, 6 live cloud checks). Live-data evidence comes from the Level-3 runs and `scripts/gold_validate.py`.

All tests use **real Silver spectra** (pilot extract of spectra@v5, git-ignored). Where a test needs a perturbed input (NaN, constant, drift, a 261005 path label), it modifies a **copy** of a real spectrum and says so in the test.

| # | Condition | Expected | Actual | Status | Evidence |
|---|---|---|---|---|---|
| 1 | Valid real Silver spectrum accepted | ELIGIBLE/WARNING, finite output | as expected | **PASS** | `test_01_valid_real_spectrum_accepted` |
| 2 | Invalid spectrum rejected with reason | INVALID + `NONFINITE`, no output | as expected | **PASS** | `test_02_…` |
| 3 | Original Silver data unchanged | input arrays identical; Silver versions 5/4/3 | identical; versions unchanged | **PASS** | `test_03_input_unchanged`, validator `silver_versions_unchanged`, runner hash assertion |
| 4 | Original wavenumber axis retained | native 882-pt grid, no interpolation | as expected | **PASS** | `test_04_…`, `grid_id` reference |
| 5 | Non-finite intensities safe | INVALID, other rows unaffected | as expected | **PASS** | `test_05_…` |
| 6 | Constant spectrum safe | INVALID `FLAT_SPECTRUM`; SNV refuses | as expected | **PASS** | `test_06_…` |
| 7 | Zero-norm spectrum safe | L2 refuses, no inf | as expected | **PASS** | `test_07_…` |
| 8 | High-AB flagging configurable | threshold changes flag counts | 0.2 AU flags more than 50 AU (0) | **PASS** | `test_08_…`, `test_extreme_absorbance_classified` |
| 9 | Baseline algorithm executes | AsLS removes an added drift < 0.02 AU; rubber-band ≤ signal | as expected | **PASS** | `test_09_…`, `test_09b_…` |
| 10 | Baseline preserves features | clear-peak loss ≤ 2% | 0.78% (pilot, 4,000 spectra) | **PASS (engineering tolerance)** | `test_10_…`, `phase4_gold_validation.json` |
| 11 | Smoothing configuration validated | even window, high order, wide window rejected | as expected | **PASS** | `test_11_…` |
| 12 | Normalization numerically stable | L2 norm = 1, SNV mean 0 / std 1 | as expected | **PASS** | `test_12_…` |
| 13 | No silent extrapolation | `harmonize` raises | raises | **PASS** | `test_13_…` |
| 14 | Config hash deterministic | same params give same id; different give different | as expected | **PASS** | `test_14_…` |
| 15 | Identical reruns, no duplicates | 0 new rows | 0 new rows (pytest and live 36,864-spectrum rerun) | **PASS** | `test_15_…`, Level-3 rerun `todo=0, n_new_rows=0` |
| 16 | Failed batch recovery safe | FAILED run not complete; resume gives identical result | live: crash after 8,192 spectra, resume 28,672, bitwise identical | **PASS** | `test_16_…`, validator `bitwise_identical_after_crash_and_resume` |
| 17 | Gold preserves Silver→Bronze lineage | Drive id, S3 version, Bronze URI, Silver versions | complete (0 missing) | **PASS** | `test_17_…`, validator |
| 18 | Sample 261005 excluded | EXCLUDED `UNSUPPORTED_SOURCE` | as expected | **PASS** | `test_18_…`. Note: Silver contains 0 spectra from 261005, so the rule is a guard for future data. |
| 19 | Every input has a status | statuses cover all inputs, reasons for non-processed | as expected; full population 3,056,640 = 2,820,041 + 236,261 + 137 + 201 | **PASS** | `test_19_…`, profile accounting |
| 20 | No unapproved paid workload | runner refuses S3 store; 0 Databricks runs since phase start | as expected | **PASS** | `test_20a_…`, `test_20b_…` (live API) |

**Additional edge cases (all PASS):**
- Schema enforcement (`test_schema_enforced`) and rejected incompatible configs (`test_incompatible_config_rejected`).
- A new config is a new version that doesn't overwrite the old one (`test_new_config_is_new_version_not_overwrite`).
- Exact repeatability (`test_deterministic_repeat_exact`) and zero-variance / near-empty inputs.
- Smoothing degrades peaks, which documents the benchmark finding.
- Axis validation, rule documentation and the water flag being disabled by default.

**Not tested / not claimed:**
- Full-population **processing**. Only screening ran on all 3.06M spectra, and processing ran on the 36,864-spectrum pilot.
- Cross-environment numerical tolerance.
- Databricks/UC Gold tables (not created; needs approval).
- Polymer identification accuracy (out of scope; no reference library).
