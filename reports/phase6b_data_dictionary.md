# Phase 6B Data Dictionary (local dashboard)

Every source below is a local file produced earlier in the project. The dashboard and copilot read them only; nothing is written to Bronze, Silver or Gold.

## Local sources

| Source | Rows | Scope | Used for |
|---|---:|---|---|
| `data/gold/pilot_silver.parquet` | 36,864 | LOCAL_SLICE: 36 tiles, stratified on purpose (clean, very strong absorbance, below-zero dips, broken pixels, random); **not representative** | spectra (absorbance, sample and reference single channel), pixel coordinates, Silver flags |
| `data/gold/pilot_tiles.csv` | 36 | LOCAL_SLICE | stratum per tile |
| `data/gold/profile_parts/*.parquet` | 3,056,640 | FULL_SILVER (Phase 4 per-spectrum metrics) | full-dataset QC, per-tile ranking |
| `reports/phase4_silver_profile.json` | — | FULL_SILVER summary | historical counts, status by sample |
| `data/gold/silver_tiles_v4.parquet` | 2,985 | FULL_SILVER tiles | instrument sample name (SNM), grid, resolution, scans, Drive id, S3 version, checksum match |
| `reports/google_drive_inventory.csv` | 21,265 | all Drive files | expected inventory (OPUS `.0` count), file types, modification dates |
| `data/samples/*.0` | 2 (1 truncated) | single OPUS files | verified instrument metadata (date, instrument, detector, operator, method) |
| `data/gold/delta/gold_preprocessed_spectra`, `gold_processing_runs` | 36,800 / 2 runs | TRIAL_GOLD (C_asls_l2, not lab-approved) | processed derivative and run log |
| `reports/*.md`, `dashboard/README.md` | — | documentation | copilot document search (BM25, cited by file, heading and lines) |

**Derived (new, versioned, separate):** `data/derived/dashboard/tile_qc_<qc-hash>.parquet` holds per-tile QC counts for all 2,985 tiles. They are recomputed with `classify()` from the stored Phase 4 metrics, and the totals reproduce the published counts exactly (2,820,041 / 236,261 / 137 / 201). The file is keyed by the QC configuration hash and can be deleted and rebuilt at any time.

## Domain model (`dashboard/intelligence/`)

| Entity | Class | Key fields |
|---|---|---|
| Sample | `SampleRecord` | `sample_id` (leading 6 digits of the folder name), `folder` (exact original), `facts[Fact(field, value, source, status)]`, aliases (instrument SNM base), file counts, `expected_opus_files`, tiles, QC counts (full Silver), stages, `gold_status`, limitations, `ambiguous_with` |
| Tile | `TileRecord` | `tile_id` = SHA-256 of the OPUS file, sample, region and tile number (parsed from the instrument file name), instrument sample name, npx×npy, n_points, wavenumber range, resolution, scans, Drive id, S3 version, checksum match, in local slice, stratum |
| Pixel spectrum | `SpectralSet` row + `SpectrumRef` | spectrum_id, tile, pixel_row/pixel_col (row 0 at the top, as recorded), axis in cm⁻¹, values (read-only array), value kind and units, raw or processed, provenance, Silver flags |
| Processing record | Gold run log + `AnalysisContext.processing` | stage, algorithm, parameters, config id, input version, approval status (none approved) |
| Scope | `Scope(kind, label, source)` | FULL_SILVER, LOCAL_SLICE, SAMPLE, TILE, SPECTRUM, TRIAL_GOLD, UPLOAD, SYNTHETIC |
| Active context | `AnalysisContext` | dataset, sample, tile, pixel, channel, wavenumber window, QC thresholds, processing settings, comparison list |

## Trust levels for sample facts

| Status | Meaning | Example |
|---|---|---|
| verified (instrument metadata) | recorded by the LUMOS-II in the OPUS file | sample name `RN0706-5_Rep1`; LUMOS-II; acquisition date 2026/10/08 20:15:49 (GMT-5), from one local tile only |
| verified (project manifest) | Drive inventory or Phase 2 lineage | folder name, Drive modification dates |
| computed | derived by project code | upload fingerprint |
| filename clue (unverified) | read from the folder name only | field code `RN0706-4`, replicate `Rep2`, text "Snake after Boise Owytee" |
| not recorded | absent from every local source; never guessed | sample type, collection location, collection date, meaning of the 6-digit id |

## Samples (as discovered)

| Sample | OPUS files in Drive | Decoded tiles | Silver spectra | Local tiles | Gold |
|---|---:|---:|---:|---:|---|
| 261005 | 0 | 0 | 0 | 0 | excluded (cube and NPZ only) |
| 261008 | 471 | 471 | 482,304 | 16 | trial pilot only |
| 261009 | 2,515 | 2,514 (1 truncated) | 2,574,336 | 20 | trial pilot only |
