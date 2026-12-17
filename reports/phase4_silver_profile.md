# Phase 4A: Verified Silver Audit and Scientific Profile

**Basis:** every count below is **MEASURED on all 3,056,640 spectra** of Silver `workspace.ftir_silver.spectra` at Delta **version 5** (`opus_tiles` v4, `quarantine` v3), unless it's labelled *pilot estimate*. The profile was computed locally from the active Parquet files (read-only, no Databricks compute). Evidence: `reports/phase4_silver_profile.json`, per-spectrum metrics in `data/gold/profile_parts/` (git-ignored). To reproduce: `scripts/gold_profile_silver.py` then `scripts/gold_profile_summary.py`.

## 1. Verified structure

| Item | Verified value |
|---|---|
| Catalog / schema | `workspace.ftir_silver` (UC managed storage `s3://qsd-ftir-silver/delta/__unitystorage/...`) |
| Tables | `spectra` (v5, 518 files, 3,056,640 rows), `opus_tiles` (v4, 2,985), `quarantine` (v3, 1), `ingest_runs` (v8) |
| Delta features | reader v3 with `deletionVectors` and `v2Checkpoint` declared; **0 files carry a deletion vector** (insert-only history). The local reader asserts this before reading. |
| Spectrum id | `spectrum_id` = sha256(source_sha256:pixel_index); 3,056,640 unique |
| Source file id | `source_sha256` (2,985 tiles); `bronze_path`; lineage to `drive_file_id` and `s3_version_id` via `opus_tiles` |
| Pixel / tile | `pixel_index` 0–1023, `pixel_row` / `pixel_col` 0–31 (all valid), `cube_row` |
| Spectral grid | **one grid only**: n_points = 882, first = 3996.3595174737193, last = 1199.860125182737 cm⁻¹, spacing 3.174 cm⁻¹ (uniform), descending |
| Arrays | `absorbance`, `sample_single_channel`, `reference_single_channel` as `ARRAY<FLOAT>` (float32, as recorded) |
| Semantics | `absorbance` is the OPUS AB block (= log10(ScRf/ScSm), proven in Phase 3); no transmittance stored |
| Parser | `ftir_platform.opus/1.0.0` (single version) |
| Silver QC flags | `AB_ABOVE_2_5`: 200,925; `AB_BELOW_NEG_0_1`: 14,024; `NONFINITE_VALUES`: 201 |
| Sample metadata | 2 samples present: 261008_RN0706-5_Rep1 (471 tiles), 261009_RN0706-11_Rep1 (2,514 tiles). **261005 has 0 spectra in Silver.** |
| Run lineage | `ingest_runs` plus `run_id` / `parser_version` / `ingested_at` on every row |

## 2. Gold QC status (measured, mutually exclusive, sums to the input)

| Status | Count | Share | Rule |
|---|---:|---:|---|
| ELIGIBLE | 2,820,041 | 92.26% | no Gold flags |
| WARNING | 236,261 | 7.73% | processable, with flags (below) |
| EXCLUDED | 137 | 0.004% | `HIGH_AB_BROADBAND`: ≥50% of points above 2.5 AU (opaque pixel) |
| INVALID | 201 | 0.007% | `FLAT_SPECTRUM`: AB is constant **6.0**. These are **exactly** the 201 Silver `NONFINITE_VALUES` pixels (sample channel NaN), i.e. an instrument fill value for dead pixels. |
| **Total** | **3,056,640** | 100% | |

By sample:
- **261008:** 470,123 ELIGIBLE / 12,181 WARNING.
- **261009:** 2,349,918 ELIGIBLE / 224,080 WARNING / 137 EXCLUDED / 201 INVALID.

Gold flag counts (one spectrum can have several): `HIGH_AB_BANDS` 200,587 · `NOISY_SATURATED` 32,771 · `CO2_INTERFERENCE` 27,301 · `NEGATIVE_AB` 14,024 · `LOW_SNR` 4,363 · `HIGH_AB_BROADBAND` 338 · `FLAT_SPECTRUM` 201.

Absorbance arrays contain **no NaN or inf** (0 spectra). The Silver `NONFINITE_VALUES` flag refers to the single-channel arrays.

## 3. Measurement rule behind every flag (`src/ftir_platform/gold/spectral_qc.py::RULES`)

| Flag | Rule (defaults in `QCConfig`) |
|---|---|
| NONFINITE | any NaN or inf in absorbance |
| FLAT_SPECTRUM | peak-to-peak AB < 1e-6 |
| HIGH_AB_BROADBAND | max AB > 2.5 **and** fraction of points > 2.5 ≥ 0.5 |
| HIGH_AB_BANDS | max AB > 2.5 and fraction < 0.5 |
| NOISY_SATURATED | among points > 2.5, 2nd-difference noise > 5 × quiet-region noise |
| NEGATIVE_AB | min AB < −0.1 |
| LOW_SNR | (max of C–H 2800–3100 / fingerprint 1200–1800) − median(quiet) over quiet noise < 10 |
| CO2_INTERFERENCE | mean AB 2330–2370 − mean of shoulders (2270–2300, 2400–2430) > 0.05 AU |
| WATER_VAPOUR | **disabled.** v1 (1450–1750) overlaps polymer bands and flagged 53% of the pilot. v2 (3700–3900) is confounded by FPA noise there being about 5× the quiet-region noise and flagged 95%. The metric is still recorded; a valid test needs a vapour reference spectrum. |

Noise = std(2nd difference in 1950–2150 cm⁻¹) / √6.

## 4. Key profile results

| Metric (all spectra) | p5 | p50 | p95 | p99 |
|---|---:|---:|---:|---:|
| max AB | 0.080 | 1.716 | 2.558 | 2.816 |
| min AB | −0.009 | 0.631 | 1.012 | 1.154 |
| quiet-region noise (AU) | 2.3e-4 | 7.5e-4 | 1.9e-3 | 3.5e-3 |
| SNR | 137 | 747 | 1,765 | — |
| baseline drift (AU, 3850–3990 minus 1200–1300) | −0.444 | −0.093 | 0.146 | 0.230 |
| CO2 excess (AU) | −0.022 | 0.003 | 0.031 | 0.049 |

**High absorbance, re-evaluated:**
- **Prevalence:** 200,925 spectra (6.57%) exceed 2.5 AU. That's 1.53% of sample 261008 and 7.52% of 261009, spread over 2,393 of the 2,985 tiles (tile-level share: median 2.8%, p95 24.9%).
- **It is not mostly saturation.** Among high spectra, a median of just 2 of 882 points (0.23%) exceed 2.5, so the excess is narrow peak tops rather than an opaque pixel. Only 16.3% show the noisy detector-floor signature.
- **Location:** for **89%** of them (178,798) the maximum is at **3100–3700 cm⁻¹**, the broad O–H stretch, and many show a companion band near 1640 cm⁻¹. This pattern is consistent with **liquid water or a hydrated matrix**. 11,335 peak in the C–H stretch region (2800–3100, which could be strong polymer bands) and 4,951 at the 1200–1300 low-wavenumber edge (substrate cut-off).
- **Interpretation, which needs lab confirmation:** this is most likely matrix or water absorption, not detector saturation and not "thick particles" in general.
- **Threshold sensitivity:** 66.3% of spectra exceed 1.5 AU, 29.1% exceed 2.0, 6.57% exceed 2.5, 0.25% exceed 3.0 and 0.011% exceed 3.5. The threshold is therefore a **scientific decision**.

**Elevated absorbance floor:** the median minimum AB is 0.63, so most pixels sit on a substantial offset. That's consistent with a strongly absorbing or scattering substrate.

**Variability** (*pilot estimate*, cosine similarity of 1,500 Gold-processed spectra): within a tile 0.909; same sample, other tiles 0.776; between samples 0.747.

## 5. Reproducible stratified sample

`scripts/gold_build_pilot.py --tiles-per-stratum 4 --seed 20261110` selects 36 tiles (36,864 spectra) using Silver flags, per sample:
- **Strata:** clean, high_ab, negative_ab, nonfinite (261009 only; 261008 has none) and random.
- **Manifest:** `data/gold/pilot_tiles.csv`.
- **Level-2 subset:** 60 pixels per tile (seed 20261110), 2,160 spectra.
