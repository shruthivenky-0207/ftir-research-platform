# Phase 5 Engineering Report: Polymer-Matching Core Engine

**Window:** 2026-11-10 00:58:36 UTC onward. Monotonic timer: Phase 4 documents done at 2.6 min, Phase 5 tests and pilot done at 6.0 min.
**Verdict: Phase 5: CORE ENGINE IMPLEMENTED AND TESTED.** Scientific validation hasn't started: there's no approved reference library and no ground truth.

## Implemented (`src/ftir_platform/identification/`)

| Module | Capabilities |
|---|---|
| `configuration.py` | `MatchingConfig` (methods, `top_k`=5, `min_overlap_points`=200, `mask_ranges`, same-mode requirement, decision policy). Canonical JSON produces a `config_id` (sha256, label-independent); `validate()` rejects unknown methods, `top_k` < 1 and inverted masks. Thresholds default to **None** (no production thresholds are invented). |
| `reference_library.py` | `Reference` (stable `ref_id`, material, category polymer/nonplastic, axis, intensities, mode, technique, source, license, instrument, resolution, processing history, `is_test_fixture`, sha256 `checksum`). `validate_reference` codes: MISSING_LABEL, INVALID_CATEGORY, INVALID_MODE, INVALID_SOURCE_METADATA, EMPTY_SPECTRUM, INCONSISTENT_DIMENSIONS, NONFINITE_VALUES, DUPLICATE_AXIS, NONMONOTONIC_AXIS. `ReferenceLibrary`: deterministic order, content-hash `version`, `manifest()`, `aligned_matrix()` (Phase 4 `harmonize`, **no extrapolation**, rejects INCOMPATIBLE_MODE / INSUFFICIENT_OVERLAP). Fixtures can't be approved. **`production_library()` is empty and unapproved.** |
| `spectral_matching.py` | Vectorized **Pearson** [−1, 1] (higher better), **cosine** [−1, 1] (higher better), **SAM** [0, π] radians (lower better). Each pair is compared on points that are finite in both and unmasked. Constant or zero-norm vectors give NaN (never a fake score). Inputs are copied, never modified. `top_k` is deterministic, with ties broken by `ref_id`. |
| `unknown_detection.py` | `identify()` produces reference-level Top-K records (spectrum_id, ref_id, material, category, method, raw score, score direction, rank, overlap, QC status, library and version, `match_config_id`, `ident_version`) plus **one decision per spectrum**. States: CANDIDATE_POLYMER, CANDIDATE_NONPLASTIC, AMBIGUOUS, UNKNOWN, UNCLASSIFIABLE_QUALITY, PROCESSING_FAILURE, each with a recorded rationale. Material aggregation takes the **best reference per material**, so there's no reference-count bias. A candidate state requires an approved library, or the explicit `engineering_mode=True` for fixtures. Every decision carries `validated: False` and the semantics "uncalibrated similarity score; not a probability". **There's no probability or confidence field.** |

Derivative matching was **not implemented** (it was optional; the three core methods came first).

## Verified (captured outputs)

| Command | Exit | Result |
|---|---|---|
| `.venv/bin/python -m pytest tests/identification/ -q -p no:cacheprovider --durations=0 > reports/phase5_pytest_output.txt 2>&1` | 0 | **25 passed**, 0 failed, 0 skipped, 0 errors, 0.22 s |
| `.venv/bin/python -m pytest -q -m "not cloud" -p no:cacheprovider > reports/phase5_full_offline_pytest_output.txt 2>&1` | 0 | **75 passed**, 7 deselected (live-cloud tests, not run), 0 failed, 17.64 s |
| Real-data pilot (`reports/phase5_pilot_output.txt`) | 0 | See below |

**Real-data pilot:** 36,800 real Gold-processed spectra (local Phase 4 pilot store, `C_asls_l2`).
- **Empty production library:** 36,800 UNKNOWN (`NO_VALID_REFERENCES`), 183k spectra/s.
- **Synthetic fixtures, no threshold:** 36,800 UNKNOWN (`NO_ACCEPTANCE_THRESHOLD_CONFIGURED`).
- **Fixtures with engineering thresholds (0.9 / 0.02) in engineering mode:** 36,800 UNKNOWN (`BELOW_MIN_SCORE`).
- **Throughput:** about 16,900 spectra/s for 3 references × 3 methods (331,200 match rows). Peak RSS 2.4 GB, including the loaded pilot.
- **What this shows:** the engine abstains on real data rather than forcing labels. **It says nothing about identification accuracy.**

## Not implemented (deferred)

- Derivative-based similarity.
- Diagnostic-band verification, which needs lab-confirmed band tables cited against the approved library.
- Calibration and grouped-split validation, which need ground truth.
- Delta tables `gold_reference_catalog`, `gold_polymer_matches`, `gold_polymer_identifications`, `gold_identification_runs`, `gold_identification_validation`. The record fields above define their schemas, but none are created; they need Approval A or an equivalent.
- A Databricks job.

## Scientific blockers

1. **No approved reference library** (Q7). The production catalog is empty, so every real identification is UNKNOWN by design.
2. **Preprocessing not approved** (Q1–Q5): the baseline method, the 1199–1250 cm⁻¹ mask and the background-pixel rule all change the matching inputs.
3. **No independent ground truth.** Accuracy, false-polymer rate and calibration are **UNKNOWN**.
4. **No acceptance thresholds.** `min_score` / `min_margin` must come from validation on labelled data, not engineering placeholders.

## Operational blockers

- Gold Approval A (tables) is PENDING USER.
- Approval B (full run) is BLOCKED.
- Databricks billing is NOT VERIFIED.
- Sample 261005 is BLOCKED; the new NPZ evidence is in `sample_261005_recovery_request.md`.
- AWS key …WARL is still Active (PENDING USER).

## Next phase (priority order)

1. Send `phase4_lab_questions_email.md` and `sample_261005_recovery_request.md` (user action).
2. **On receiving the reference library:**
   - Load it as `Reference` objects with real provenance and license.
   - Check mode and technique compatibility (transmission-FPA vs ATR).
   - Set `approved_for_identification=True` only with PI sign-off.
3. Get independently characterized particles. Build a **specimen-grouped** validation split (tiles and regions are never shared across splits). Calibrate `min_score` / `min_margin` and report precision, recall, false-polymer rate and the unknown rate, with denominators.
4. Add diagnostic-band checks with cited band tables. Optionally add derivative matching.
5. After Approvals A and B and verified billing: Gold UC tables, then a bounded Databricks pilot of matching, then the full run.
