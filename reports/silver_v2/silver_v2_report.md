# Silver v2: upstream subtraction compatibility, quality layer, tile-grain Databricks job

Status date 2026-11-21. Patch is uncommitted (review it with `git status`; the repo has no commits yet).

## 0. Status at a glance

| Item | Status |
|---|---|
| Gavin repo `GavinM00re/microplastic-dashboard-v4` | **BLOCKED: HTTP 404** for GitHub account `shruthivenkataraman07`. No commit pinned. |
| Upstream subtraction evidence (Bronze) | Traced (section 1). Generating code, mask registration and parameters unavailable, so corrected = NULL with explicit status. |
| Existing detectors | Bit-identical reproduction (36/36 tiles × 3 methods), precomputed in Silver v2 |
| Fixture run in Databricks | **Done.** Run `906504333776185` (process), all 22 validation checks pass (`1119474288205291`) |
| Silver output | `s3://qsd-ftir-silver/_staging/silver_v2/fixture36/`: 110 objects, 419 MB, listed with AWS `ftir-research` (IAM user Shruthi) and from Databricks |
| Operational checks | 12/12 pass (`592346185541729`) |
| Anomaly evaluation | Done in Databricks (`532472298611114`), section 3 |
| Performance target (10×) | **Not met** at fixture scale: v2 common stage 0.8× v1, v2 full 0.5× (section 5) |
| Full Bronze backfill | Not run (separately scoped; needs your go-ahead) |

### Databricks run IDs (workspace `dbc-cf3e3b85-f118`, serverless, env v3, STANDARD)
| Run ID | Task | Result |
|---|---|---|
| 906504333776185 | process fixture36-r1 (cold, 37 objects) | SUCCESS: 36 tiles, 36,864 spectra, 1 quarantined, 70.1 s pipeline time |
| 1119474288205291 | validate fixture36-r1 | SUCCESS: 22/22 checks |
| 76977518761951 | process fixture36-r2 (unchanged rerun) | NOOP: 0 decoded, 37 skipped, 5.5 s |
| 532472298611114 | evaluate | SUCCESS |
| 592346185541729 | optest | SUCCESS: 12/12 checks |
| 480511333349205 | bench | SUCCESS |
| 452145915820969 | (cancelled before start: manifest folder missing) | not used |

### Verified paths
- Bronze (read-only): `s3://qsd-ftir-bronze/raw/ftir_samples/`. Volume `workspace.ftir_bronze.raw_samples`, credential `ftir_bronze_read` (role `databricks-uc-ftir-bronze-read`, read_only=true), external location `ftir_bronze_raw` (read_only=true).
- Silver v2 (write): `s3://qsd-ftir-silver/_staging/silver_v2/fixture36/`. Volume `workspace.ftir_silver.staging` → `s3://qsd-ftir-silver/_staging`, credential `ftir_silver_rw`, external location `ftir_silver`. Volumes are owned by `shruthivenkataraman07@gmail.com`; a service principal holds READ_VOLUME only.
- Published Silver v1 `workspace.ftir_silver.*` (`s3://qsd-ftir-silver/delta/`): read only, for parity.
- Code: `/Workspace/Users/shruthivenkataraman07@gmail.com/ftir/pipeline_v2/` (v1 `pipeline/` untouched).

## 1. Gavin / upstream subtraction: trace and formula inventory

The dashboard repository could not be opened, so its code path from outputs back to the subtraction function **is not traced**. What the lab files in Bronze establish about the upstream values such a dashboard consumes is below. All of it was read through Drive (read-only), from the same objects that are in Bronze.

| Evidence (Bronze path pattern) | Finding |
|---|---|
| `*/prediction_descriptions.yaml` (`preds_v3`) | `background_subtraction: size-gated adaptive (inpainting <=55um, annular >55um)`, `prior_shift: true`, 882-channel spectra, `pipeline_version: V3.0 Two-Stage Cascaded`. Earlier versions: `annular ring` (preds2, preds_current), none (preds1). |
| `*_subtraction_summary.csv` (261009: 1,401 objects; 261005) | One row per **particle object**: `d_eq_um, size_category, method_used, co2_inpainted`. 261009: small → `pca_inpaint` (1,353, max d_eq 54.93 µm), large → `flat_annular_mean` (48, min d_eq 55.19 µm). No exceptions. `co2_inpainted = True` on every row. |
| `*/reg*/ftir_<n>.csv` | Corrected spectrum per object. Counts equal summary rows in all 12 regions of 261009 (e.g. reg1 185, reg5 191). |
| Axis | `ftir_<n>.csv` wavenumbers equal the OPUS axis exactly (max abs diff 0.0 cm⁻¹) for the first 866 of 882 points. Upstream **drops < 1250 cm⁻¹** (16 points). |
| Negative values | **Undetermined.** 261008 reg11 `ftir_1.csv` has 858/866 exact zeros (min 0.0). 261009 reg1 `ftir_1.csv` has none (min 0.086). |
| CO2 window | 2280–2400 cm⁻¹ second-difference std is ~2× lower than at 2000–2200 cm⁻¹, consistent with inpainting. |
| `FPA_bkgd_positions.csv` | One background stage position per region (image-less). This is the instrument reference already in ScRf, so AB = log10(ScRf/ScSm) is the first subtraction, verified to < 2e-7. |
| `FPA_positions.csv`, `coco_annotations.json` | Tile k ↔ `pos_num` k with `pix_x/pix_y` in a brightfield image tile. Particle polygons are in image pixels. One FPA tile ≈ 85 image px (≈ 2.09 µm/px). Tiles outnumber objects (reg1: 321 against 185), so large particles span tiles. |

Order relative to other processing: instrument ratio (ScRf/ScSm → AB) → particle segmentation (COCO) → size gate → annular mean (large) or PCA inpaint (small) → CO2 inpaint → axis truncation at 1250 cm⁻¹ → (prior shift, `wPrior_Shift`) → classification. Units: absorbance (AU) on cm⁻¹. Pixel orientation of the decoded tile is verified (`cube_row = npy-1-pixel_row`, exact equality with the lab cube). Image↔FPA orientation is **not** established.

**Still blocked (needs Gavin's repo or the lab script):** mask→FPA-pixel registration, annulus inner/outer radii, the "flat" criterion, PCA basis and component count for inpainting, the prior-shift step, negative-value handling, and the dashboard's derived metrics. To reproduce, we need the repo access (or an export of its source at a pinned commit) plus 2–3 large-particle objects for annulus parity.

**Implemented** (`src/ftir_platform/silver_v2/subtraction.py`, compat setting `upstream_size_gated_v3_evidence`, `verified=False`):

- No reference → `REFERENCE_UNAVAILABLE`, corrected = NULL.
- Axis mismatch → `REFERENCE_INCOMPATIBLE`.
- Small particle → `METHOD_NOT_REPRODUCIBLE`.
- Large particle with a *supplied* mask and annulus → `COMPUTED_UNVERIFIED`.

The decoded spectrum is never modified. The fixture has no registered references, so every pixel gets `REFERENCE_UNAVAILABLE`.

## 2. Existing quality work: inventory (the baseline)

| Detector | Location | Reproduced as |
|---|---|---|
| Silver v1 flags (`NONFINITE_VALUES`, `AB_ABOVE_2_5`, `AB_BELOW_NEG_0_1`, `NONPOSITIVE_SINGLE_CHANNEL`) | `src/ftir_platform/silver.py::_qc_flags` | `silver_v2/baseline.py::v1_flags` (vectorized, identical lists) |
| Gold QC metrics + status (ELIGIBLE/WARNING/EXCLUDED/INVALID) | `src/ftir_platform/gold/spectral_qc.py::spectrum_metrics, classify` | imported unchanged |
| Dashboard anomaly: robust distance, PCA reconstruction, spatial neighbourhood; robust z > 3.5 | `dashboard/intelligence/anomaly.py::score` (used by `views/anomaly_investigator.py`, `calculation_engine.py::tile_anomaly`) | `baseline.py::dashboard_score`. **Bit-identical scores and flags on 36/36 tiles × 3 methods** (and shape-only). Spatial is 1.36× faster. |
| Tile QC counts | `dashboard/intelligence/calculation_engine.py::population_tile_qc` (cached `data/derived/dashboard/tile_qc_<hash>.parquet`) | precomputed in `tile_summary` (gold status counts, v1 flag counts, baseline flag counts) |
| Group comparison / ROIs | `dashboard/intelligence/hyperspectral.py` | unchanged (interactive) |
| `~/microplastics/01_FTIR_Raw_Data_Exploration.ipynb` | file-inventory EDA only; no QC logic | n/a |

## 3. Enhanced quality layer (EXPERIMENTAL; no rule is lab-approved)

`silver_v2/quality.py`, thresholds versioned in `config.EnhancedQualityConfig` (config_id hash in every row). Continuous metrics (`pixel_quality`) are stored separately from decisions (`pixel_decisions`: `excluded = false` always, `artifact_rule_status = EXPERIMENTAL_NOT_APPROVED`). No reason code is a polymer label (tested).

- **Spectrum level.** NONFINITE, FLAT, DEAD_ELEMENT (ScSm collapse), SATURATED (informational: physical), and SPIKE. A spike is measured against the neighbour residual, with a local 32-point noise scale and a width of 2 points or fewer. That width is below the 8 cm⁻¹ instrument resolution, which spans ~2.5 points. The 1200–1300 cm⁻¹ edge is excluded, pending the lab decision on 1200–1250. Also DRIFT_OUTLIER and ISOLATED_BROADBAND (offset/slope deviation without band structure).
- **Particle protection.** COHERENT_REGION applies when the deviation vector matches 2 or more neighbours (cosine ≥ 0.8). Such pixels are never artifacts. A single deviating pixel with bands is ISOLATED_OUTLIER, which is informational.
- **Tile level.** Counts and fractions per code, isolated artifacts, edge vs interior rate (enrichment), 8-connected components, and STRIPE_ROW/COL. A stripe is a detector line whose quiet-region level steps from both neighbours, as a local maximum.
- **Sample level.** Leave-one-out robust z against other tiles of the same sample *and* instrument group. Each row carries the metric, denominator, reference group, n, median, MAD and reason. `INSUFFICIENT_REFERENCE` applies below 8 tiles.

Real fixture (36,864 spectra, local): SPIKE 130, ISOLATED_BROADBAND 372, COHERENT_REGION 1,820, STRIPE_ROW 32 (one tile, edge row 31), NONFINITE 43, DEAD_ELEMENT 13, SATURATED 241.

### Evaluation

The Databricks run (`532472298611114`, on the Silver v2 output, config `8c9f04ddccb79a8f`) is in `reports/silver_v2/evaluate_evaluate-r1.json`; its numbers are below. The local preliminary table further down agrees within a few points.

| Class (n) | Baseline robust | Baseline any of 3 | Enhanced (default) | Enhanced at robust budget | Robust at enhanced budget |
|---|---|---|---|---|---|
| UNTOUCHED (36,864): flag rate | 5.5% | 8.7% | **1.6%** | 5.6% | 1.6% |
| PARTICLE_PATCH_3 (315): false flags | 74.6% | 87.9% | **6.7%** | 7.0% | 54.0% |
| PARTICLE_PATCH_5 (875): false flags | 76.8% | 83.9% | **4.7%** | 5.9% | 51.3% |
| PARTICLE_PIXEL_1 (35, ambiguous) | 71.4% | 97.1% | 34.3% | 37.1% | 54.3% |
| NAN_DROPOUT | 0% | 0% | **100%** | 100% | 0% |
| FLAT | 1.4% | 69.4% | **100%** | 100% | 0% |
| DEAD_ELEMENT | 100% | 100% | 100% | 100% | 97.9% |
| SPIKE_STRONG / WEAK | 0% / 0% | 1.4% / 5.6% | **29.9%** / 1.4% | 66.0% / 9.0% | 0% / 0% |
| OFFSET_STRONG / WEAK | 32.6% / 0.7% | 62.5% / 29.9% | 32.6% / 24.3% | 39.6% / 29.2% | 11.1% / 0% |
| DRIFT | 23.6% | 43.8% | 28.5% | 32.6% | 4.9% |
| STRIPE_ROW / COL | 8.2% / 10.4% | 24.9% / 25.9% | 29.5% / 19.1% | 33.1% / 25.2% | 2.0% / 2.3% |

### Preliminary evaluation (LOCAL, same 36 tiles, kept for traceability)

`reports/silver_v2/evaluation_local_preliminary.json`. Lab-reviewed examples: **none exist**. All positives are controlled synthetic defects in memory and are never written to Silver. Conclusions are limited to these defect models.

| Class (n) | Baseline robust | Baseline any of 3 | Enhanced (default) | Enhanced at baseline-robust budget |
|---|---|---|---|---|
| UNTOUCHED real pixels (36,864): flag rate | 5.5% | 8.7% | **1.6%** | 5.6% |
| PARTICLE_PATCH_3 (315): false flags | 74.6% | 89.2% | **7.3%** | 8.3% |
| PARTICLE_PATCH_5 (875): false flags | 76.7% | 84.1% | **6.1%** | 7.3% |
| PARTICLE_PIXEL_1 (35, ambiguous) | 71.4% | 100% | 42.9% | 45.7% |
| NAN_DROPOUT (144) | 0% | 0% | **100%** | 100% |
| FLAT (144) | 0% | 67.4% | **100%** | 100% |
| DEAD_ELEMENT (144) | 100% | 100% | 100% | 100% |
| SPIKE_STRONG / WEAK (144 each) | 0% / 0% | 2.8% / 2.8% | **35.4%** / 0.7% | 72.2% / 9.0% |
| OFFSET_STRONG / WEAK | 33.3% / 1.4% | 61.8% / 31.9% | 34.0% / 28.5% | 38.9% / 34.7% |
| DRIFT | 24.3% | 42.4% | 29.9% | 35.4% |
| STRIPE_ROW / COL (1,152 px each) | 7.0% / 6.8% | 27.7% / 25.9% | 32.3% / 22.6% | 35.9% / 28.3% |

At the matched budget (baseline z thresholds raised so its untouched rate equals the enhanced 1.6%), the baseline robust method detects ≤ 3% of every defect except dead elements.

- **Improved:** NaN dropout, flat, spike, coherent particle regions, and the untouched flag rate.
- **Worsened or not better:** the "any of 3" baseline beats the enhanced layer on strong offsets (61.8% against 34.0%) and drift (42.4% against 29.9%), at 5× the untouched flag rate. The single-pixel particle false-flag rate (43%) is the main open weakness.

## 4. Databricks job and Silver v2 outputs

- Code: `src/ftir_platform/silver_v2/` (`tile.py`, `spark_job.py`, `v1_bench.py`, `evaluation.py`) and `databricks/silver_v2_job.py`.
- Runner: `scripts/run_silver_v2.sh`, the same one-time serverless `jobs submit` pattern as v1. It uses env v3 with `h5py==3.16.0` and STANDARD. Code goes to `/Workspace/Users/.../ftir/pipeline_v2/`; the v1 code is untouched.
- Input: Bronze volume `/Volumes/workspace/ftir_bronze/raw_samples` (`s3://qsd-ftir-bronze/raw/ftir_samples/`), read-only through `ftir_bronze_read`.
- Manifest: `config/silver_v2/fixture36_manifest.csv`. It lists 36 tiles (36,864 spectra) plus 1 real corrupt file (`RN0706-11_Rep1_reg1_13.0`). Every SHA-256 equals the Phase 2 migration SHA-256.
- Output: `/Volumes/workspace/ftir_silver/staging/silver_v2/fixture36/` = `s3://qsd-ftir-silver/_staging/silver_v2/fixture36/` (credential `ftir_silver_rw`). That's an isolated prefix. Published `delta/` Silver is only read (for parity).
- Tables (Delta): `spectra` (v1 columns + keys; arrays as recorded), `pixel_quality`, `pixel_decisions`, `corrected_spectra`, `tiles` (commit marker; lineage: Bronze path, sha256, length, mtime, S3 version, Drive id, Phase-2 match, parser/silver_v2 version, config_id), `tile_summary`, `quarantine`, `sample_outliers`, `ingest_runs` (config JSON, lab-decision register, timings).
- Keys: `tile_id = sha256(bronze_path)[:20]` is stable across content changes. `spectrum_id = sha256(source_sha256:pixel_index)` is unchanged from v1.
- Incremental: fingerprint (path, length, mtime, config_id). Unchanged → zero decodes. Changed → `replaceWhere tile_id IN (...)` per table, with `tiles` written last.
- Profile (local, real tile, before choosing what to optimise): v1 spends 0.51 s/tile building Arrow arrays from Python lists plus 0.10 s on `tolist`, against 0.016 s for the OPUS decode. v2 builds zero-copy ListArrays in 2 ms/tile. QC is 0.32 s/tile, after sharing the robust scale and neighbour stack and using sort-based medians.

### Commands (after re-authenticating)
```zsh
databricks auth login --profile HOUSE_OF_MINDS_FREE      # browser sign-in
aws login --profile ftir-research --remote               # for the S3 listing below
scripts/run_silver_v2.sh process  fixture36-r1           # deploy + Bronze -> Silver v2 (prints run_id)
SKIP_DEPLOY=1 scripts/run_silver_v2.sh validate fixture36-r1
SKIP_DEPLOY=1 scripts/run_silver_v2.sh process  fixture36-r2   # unchanged rerun: expect NOOP
SKIP_DEPLOY=1 scripts/run_silver_v2.sh evaluate fixture36-r1
SKIP_DEPLOY=1 scripts/run_silver_v2.sh optest   optest-r1      # own root: .../silver_v2/optest
SKIP_DEPLOY=1 scripts/run_silver_v2.sh bench    bench-r1       # v1 vs v2 cold, fresh roots, scratch removed
export AWS_PROFILE=ftir-research; aws s3 ls s3://qsd-ftir-silver/_staging/silver_v2/fixture36/ --recursive | head
```
Run IDs are appended to `reports/silver_v2/run_ids.log`, and JSON reports go to `reports/silver_v2/<task>_<label>.json`.

### Read-back query (Databricks SQL / notebook)
```sql
SELECT t.sample_id, count(DISTINCT t.tile_id) tiles, count(s.spectrum_id) spectra,
       count(DISTINCT s.spectrum_id) unique_ids, min(t.phase2_sha256_match) sha_ok,
       count(t.s3_version_id) = count(*) has_version, collect_set(t.config_id) cfg,
       collect_set(t.parser_version) parser
FROM delta.`/Volumes/workspace/ftir_silver/staging/silver_v2/fixture36/tiles` t
JOIN delta.`/Volumes/workspace/ftir_silver/staging/silver_v2/fixture36/spectra` s USING (tile_id)
GROUP BY t.sample_id;  -- expect 16 + 20 tiles, 36,864 spectra = unique_ids
```

## 5. Acceptance checks: results

**Gavin parity: BLOCKED** (repo 404). Decode-stage parity on identical inputs (`1119474288205291`), with tolerance 0 (exact, NaN-aware):

| Comparison | Rows | Mismatches | Max deviation |
|---|---|---|---|
| v2 `spectra` vs published Silver v1 `workspace.ftir_silver.spectra` | 36,864 / 36,864 matched by spectrum_id | pixel_index 0, row/col/cube_row 0, AB 0, ScSm 0, ScRf 0, v1 flags 0, NaN positions 0 | 0 |
| v2 ScSm vs lab HDF5 cube `sample/k` (flip verified) | 36 tiles, 36,864 pixels | 0 pixels, 0 NaN placement | 0.0 |
| Dashboard detector (robust/pca/spatial) port vs `dashboard/intelligence/anomaly.py` | 36 tiles × 3 methods (local, same arrays) | 0 | 0 (bit-identical) |

The upstream corrected spectra (`ftir_<n>.csv`) cannot be compared per pixel: they are per particle and the particle→pixel mapping is unavailable. Their axis equals ours exactly.

**Anomaly evaluation:** section 3. Improved: NaN dropout, flat, spikes, stripes (rows), coherent particles not flagged, untouched flag rate. Worsened: broad offsets and drift compared with "any of 3", at 5× the untouched flag rate. Single-pixel particle false flags are 34%. All positives are synthetic, so conclusions are limited to these defect models; no lab-reviewed examples exist.

**Performance** (`480511333349205`, same serverless compute, same 37-object manifest, wall time from discovery to the last committed write, S3 reads and writes included):

| Run | Wall s | Validated spectra/s | Breakdown |
|---|---|---|---|
| v1 cold | 29.6 | 1,247 | DDL 3.9, parse+stage 16.6, 3 MERGEs 9.1 |
| v1 cold repeat | **22.3** | 1,654 | DDL 3.1, parse+stage 9.0, MERGEs 10.2 |
| v2 common stage (decode + v1 flags + spectra/tiles/quarantine) | 27.9 | 1,322 | discover 3.6, decode+stage 8.2, spectra 4.1, tile tables 6.8 |
| v2 full cold | 49.7 | 742 | decode+QC+stage 16.3, pixel tables 7.7, tile tables 9.7, sample 2.9 |
| v2 full cold repeat | **44.6** | 826 | decode+QC+stage 14.3, pixel tables 7.4, tile tables 8.9 |
| v2 unchanged rerun | 5.9 | (0 decoded) | discover 3.3, diff 1.5 |
| v2 one changed tile (optest) | 29.9 | 1 tile | |
| Dashboard read, one tile | 0.8 precomputed vs 5.4 read + recompute | 6.7× | |

**Measured speedup: 0.8× on the common stage and 0.5× for the full v2 output, so the 10× target is NOT met at fixture scale.** The per-tile CPU fix is real: list-building went from 0.62 s/tile in v1 to 0.02 s/tile, measured locally. But 37 tiles spread over parallel serverless executors add only ~1–3 s of wall time. The run is dominated by fixed costs: ~3.5 s discovery, ~1–4 s per Delta commit, and the staged-write pattern. v2 commits more tables (9 against 3). The added quality cost is 16.7 s for the fixture. Remaining bottlenecks: decode+QC+stage (14 s, QC ~0.32 s/tile CPU) and tile-level writes (9 s: tiles join + summary built on the driver). Next options:
- merge the tile-level writes into fewer commits
- drop the stage round-trip for small runs
- measure at backfill scale, where per-tile compute should dominate. Not measured yet, so no claim is made.

**Operational** (`592346185541729`, 12/12): cold 3 tiles + 1 corrupt + 1 missing source; unchanged rerun 0 decodes and 0 new table versions; one changed source → 1 decode, rows replaced, others untouched; failure after the spectra write → fingerprint not committed, retry 1 decode with 0 duplicates; rerun after retry NOOP; missing subtraction reference → `REFERENCE_UNAVAILABLE`, corrected NULL; corrupt real file → `NO_SPECTRAL_DATA`. Test copies of real tiles remain in `s3://qsd-ftir-silver/_staging/silver_v2/optest/` (scratch; delete on request).

## 6. Lab decisions (unchanged, recorded in every run via `ingest_runs.lab_decisions_json`)
Water/substrate handling, absorbance thresholds (2.5 / −0.1, flags only), baseline method (none in Silver), the 1200–1250 cm⁻¹ edge (kept; excluded only from spike search; upstream truncation recorded as compat setting), background pixels, vapour reference, and polymer library are all `PENDING_LAB_APPROVAL`. Upstream particle subtraction is `BLOCKED_SOURCE_UNAVAILABLE`. The full Bronze backfill is out of scope for this run.
