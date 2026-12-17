# Phase 3, Task 2: Compute, Silver Access, Parsing and Readiness

**Status:** ✅ COMPLETE. All four approvals were granted and executed. Silver holds 2,985 OPUS tiles and 3,056,640 spectra, and every validation check passes.

## A. Real file structure (inspected from actual Bronze objects)

Each region `<sample>_reg#/` contains the following:

| Files | Count | What they are | Silver treatment |
|---|---|---|---|
| `FPA_trans/<sample>_reg#_N.0` | 2,986 | **Bruker OPUS FPA tiles** from a LUMOS-II: 32×32 pixel spectra per tile, transmission, ZnSe, 8 cm⁻¹ resolution, 3 scans, Blackman-Harris 3-term, 882 points 3996.36 → 1199.86 cm⁻¹ | **Primary source** of spectra |
| `<sample>_reg#_FPA_trans.hdf5` | 36 | Lossless repack of a region's tiles: `sample/k`, `reference/0`, `wavenumbers`, float64, vertically flipped grid | Cross-validation only (ingesting it would duplicate spectra); lineage recorded |
| `*_embeds.hdf5` (4 variants) | 144 | ML model outputs (24-d embeddings, `annot_ids`, `model_version`) | Out of scope for measured spectra; a later model-output table |
| `BF_refl/*.hdf5`, `fluo_refl_HDR/*.hdf5` | 72 | RGB microscope mosaics (uint8 450×610×3 tiles, stage origin and pixel-size attributes) | Out of scope for spectra; a later imaging table |

**Each OPUS tile holds three channels:**
- `ScSm` (sample single channel)
- `ScRf` (reference single channel)
- `AB` (absorbance)

**Each tile also holds full metadata:** instrument, optics, acquisition, Fourier transform, sample name, operator, experiment file, timestamp, stage location (LCX/LCY), FPA window origin and 5 µm pixel pitch. One small block (`0x40501c00`, 1,024-point, `DXU=PNT`) is not decoded; it's recorded as `unparsed_blocks`, never dropped silently.

**Validated identities on real files:**
- AB = log10(ScRf/ScSm) for all pixels, with max |Δ| = 1.4×10⁻⁷ across 4 tiles from 2 samples. This proves the byte layout and the channel identities.
- Tile ScSm and ScRf equal the HDF5 cube `sample/k` and `reference/0` exactly, after a vertical flip. Wavenumbers equal `linspace(FXV, LXV, NPT)` exactly.
- The 1 truncated tile (`RN0706-11_Rep1_reg1_13.0`, 4,096 B, header only) goes to quarantine with `NO_SPECTRAL_DATA`.

**Expected Silver volume:** 2,985 tiles × 1,024 pixels = 3,056,640 spectra × 882 points × 3 channels (float32), about 32 GB uncompressed.

## B. Parser selection

| Option | Assessment |
|---|---|
| **`ftir_platform.opus` (in-repo, standard library + numpy)** | **Selected.** It handles the multi-spectrum 3-D blocks these FPA tiles use, is validated on real files by mathematical identity and an exact match with the cube, and has stable quarantine reason codes. No extra serverless dependency. 6 real-file tests pass. |
| `brukeropus` (PyPI) | Candidate for an independent cross-check. Not installed: it needs inspection and approval under project rules. |
| `brukeropusreader` | Not suitable: it targets single-spectrum files, not 3-D series. |
| `spectrochempy` | Too heavy for this need. |
| `h5py` | Selected for HDF5 cross-validation and future imaging and embedding tables. Added to `requirements.txt`. |

Not every `.0` file will necessarily parse with this reader. Unknown layouts raise typed errors (`BAD_MAGIC`, `NO_SPECTRAL_DATA`, `UNSUPPORTED_DATA_SERIES`, `SHAPE_MISMATCH`, `AB_INCONSISTENT…`) and go to quarantine.

## C. Databricks compute

| Check | Result |
|---|---|
| Serverless jobs available | **Yes, with evidence.** 5 existing unrelated jobs (`house-of-minds-*`) ran SUCCESS on serverless `spark_python_task`s with environment version **"3"** and PyPI dependencies (pydantic, duckdb, statsmodels). So pip installs work. |
| Serverless SQL | `Serverless Starter Warehouse` (2X-Small, PRO, auto-stop 10 min), currently STOPPED |
| Classic compute | 631 node types and 5 cluster policies are listed, so the workspace **may not be Free Edition**. Billing status is unconfirmed. |
| `numpy` / `h5py` on serverless | numpy is in the base environment. h5py goes in as a pinned environment dependency. **NOT TESTED** until the approved run. |
| Minimum compute for the first test | One serverless job run (`STANDARD` performance target, a single Python task, environment "3", deps `h5py==3.16.0`). It reads 1 tile and 1 cube from the Bronze volume, runs the validations, and writes about 1,024 test rows to Silver staging. |
| Estimated cost of the test | If the workspace is billed: about 0.1–0.5 DBU, **under $0.50**. If it's Free Edition: $0 within quota. |
| Estimated cost of the full Silver load (later) | Rough estimate: 5–15 DBU (about $2–$7) plus about $0.70 cross-region S3 transfer (us-east-1 → us-east-2 metastore region, 34 GB). It gets refined after the test run. |

## D. Silver access model

**Existing (reused, unchanged):** IAM role `databricks-uc-ftir-bronze-read`, storage credential `ftir_bronze_read`, read-only external location `ftir_bronze_raw`, and volume `workspace.ftir_bronze.raw_samples`. **This is Bronze read access.**

**Proposed (new):**

| Resource | Config |
|---|---|
| IAM role `databricks-uc-ftir-silver-rw` | Trust: UC master role plus itself, with `sts:ExternalId` from the new credential (same pattern as Bronze). Permissions in `config/databricks_silver_integration/iam_permissions_policy.json`: List/GetBucketLocation/ListMultipartUploads on `qsd-ftir-silver`; Get/Put/Delete/AbortMultipart/ListParts on `qsd-ftir-silver/*`; self-assume. **No Bronze, no Gold, no bucket-config actions.** |
| UC storage credential `ftir_silver_rw` | Points to that role |
| UC external location `ftir_silver` | `s3://qsd-ftir-silver/`, read/write |
| UC schema `workspace.ftir_silver` | `MANAGED LOCATION 's3://qsd-ftir-silver/delta/'`. Delta tables land in the Silver bucket. |
| UC volume `workspace.ftir_silver.staging` | External, `s3://qsd-ftir-silver/_staging/`, for disposable tests through the Files API (no compute) |

**Why `s3:DeleteObject` on Silver:** Delta needs it for `VACUUM`, failed-write cleanup and checkpoint rotation. It applies to Silver only.

**Validation:** Access Analyzer found 0 findings. Simulation of 10 cases all matched expectations:
- Silver Put/Get/Delete/List: allowed.
- Bronze Get/Put/Delete: implicitDeny.
- Gold Put: implicitDeny.
- Silver DeleteBucket and PutBucketPolicy: implicitDeny.

The processing identity therefore can't modify Bronze through IAM, through UC (the read-only location), or through the Bronze bucket policy once applied.

**Rollback:**
```
databricks volumes delete workspace.ftir_silver.staging
databricks schemas delete workspace.ftir_silver
databricks external-locations delete ftir_silver
databricks storage-credentials delete ftir_silver_rw
aws iam delete-role-policy --role-name databricks-uc-ftir-silver-rw --policy-name ftir-silver-rw
aws iam delete-role --role-name databricks-uc-ftir-silver-rw
```
Plus `aws s3 rm s3://qsd-ftir-silver/_staging/ --recursive`, only if authorized.

## E. Post-approval verification plan

1. **Bronze read:** credential validation, plus a Files API read of a tile with hash comparison (no compute)
2. **Silver write:** Files API put, get, compare and delete of a disposable file in `/Volumes/workspace/ftir_silver/staging/_access_test/` (no compute)
3. **Bronze delete probe:** a Files API delete on a **non-existent** path inside the Bronze volume should be refused by UC as read-only. Real files are never targeted.
4. **Serverless compatibility:** one job run importing `numpy`, `h5py` and `ftir_platform.opus`
5. **Parse test:** 1 real tile plus the matching cube. Checks: AB identity, cube equality, finite values, monotonic axis. Writes about 1,024 validated rows to `staging/parse_test/` as Delta.
6. **Source unchanged:** hash the tile read through the volume before and after; compare the Bronze object count, bytes and versions with the Phase 2 baseline.
7. **Cleanup:** delete the staging test artifacts, if authorized.

## F. Task 3 pipeline design (ready to implement after the test)

- **Tables:**
  - `ftir_silver.opus_tiles`: one row per source file, with params JSON, `unparsed_blocks`, source sha256, Bronze path and version id, parser version
  - `ftir_silver.spectra`: one row per pixel, with `spectrum_id = sha256(source_sha256:pixel_index)`, pixel row and column (tile native order, plus the cube's flipped index), `ScSm`, `ScRf`, `AB` as `ARRAY<FLOAT>`, axis FXV/LXV/NPT, and QC flags
  - `ftir_silver.quarantine`: source path, sha256, reason code, detail
  - `ftir_silver.ingest_log`
- **Idempotent:** `MERGE` on `source_sha256` / `spectrum_id`. Already-processed sources are skipped. Re-runs produce 0 new rows (this gets tested).
- **Lineage:** Bronze key, S3 version id, Drive file id (from the Phase 2 manifest), parser version, run id, git SHA.
- **No alteration:** raw float32 values are stored as recorded, along with the instrument wavenumber order (descending). Unit conversions and baselines are Gold-layer work.


---

# Results (executed 2026-11-09, all user-approved)

## G. Silver access: created and verified

| Resource | Status |
|---|---|
| IAM role `databricks-uc-ftir-silver-rw` | ✅ created (Silver-only policy, UC trust with ExternalId) |
| UC credential `ftir_silver_rw` | ✅ validation READ/LIST/WRITE/DELETE/PATH_EXISTS = PASS |
| UC external location `ftir_silver` (`s3://qsd-ftir-silver/`) | ✅ |
| UC schema `workspace.ftir_silver` (storage root `s3://qsd-ftir-silver/delta`) | ✅ |
| UC volume `workspace.ftir_silver.staging` | ✅ |

Access-model tests (`reports/phase3_access_model_tests.json`): **9/9 PASS**, with no compute.
- Bronze: the read hash matches Phase 2. Bronze WRITE and DELETE probes (non-existent path) were refused (PermissionDenied).
- Silver staging: write, read and delete work.
- Bronze tile unchanged.

## H. Serverless compatibility and real-sample parse test

Run `963825730932891` (`reports/phase3_serverless_parse_test.json`): **15/15 PASS** in 17.6 s.
- **Environment:** serverless env "3", Python 3.12.3, numpy 1.26.4, h5py 3.16.0 (HDF5 2.0.0), `ftir_platform.opus/1.0.0`.
- **Checks:** real tile parsed, AB identity holds, all channels finite, axis monotonic and in range, exact equality with the HDF5 cube (sample, reference, wavenumbers, timestamp), 1,024 Delta rows written and read back exactly, Bronze source hash unchanged.
- **Two earlier submissions failed on script bugs before touching data.** The first hit `__file__` being undefined; the second used save mode `errorifexists`, which isn't supported. Both are fixed and recorded in the databricks-data-engineer skill.
- Staging artifacts were deleted afterwards, as approved.

## I. Pipeline runs

| Run | Purpose | Result |
|---|---|---|
| A `904208834647146` | 10 real tiles incl. the truncated one | ✅ 9 tiles, 9,216 spectra, 1 quarantine (`NO_SPECTRAL_DATA`) |
| B `237329338941805` | identical re-run | ✅ 0 to process, NOOP (**idempotent**) |
| C `383301306208583` | simulated crash after staging | ✅ failed as designed; target tables untouched. Serverless auto-retried it once, also with no rows. |
| D `845673642722781` | recovery re-run | ✅ 3 tiles, 3,072 spectra; no duplicates |
| validate | after A–D | ✅ all checks |
| E `201772886527262` | full load | ❌ `Value at index is null`. **Root cause:** some real tiles contain NaN, and pandas→Arrow silently converts NaN to null. Failed in staging, before the merge, so targets were untouched. |
| E-2 `1110581533384131` | full load with **`mapInArrow` (from_pandas=False), which keeps NaN exactly** | ✅ 2,973 tiles, 3,044,352 spectra, 8.2 min execution |
| validate | after the full load | ✅ **14/14 checks PASS** (`reports/phase3_silver_validation.json`) |

## J. Silver contents (validated)

| Check | Value |
|---|---|
| Tiles (`opus_tiles`) | **2,985**: 261008 has 471, 261009 has 2,514 |
| Spectra (`spectra`) | **3,056,640** = 2,985 × 1,024 |
| Quarantine | **1**: `261009…reg1_13.0`, 4,096 B, `NO_SPECTRAL_DATA` |
| Duplicate spectrum IDs / tile paths | 0 / 0 |
| Incomplete tiles / orphan spectra / files in both tiles and quarantine | 0 / 0 / 0 |
| Array length ≠ n_points | 0 |
| Lineage (Drive id, S3 version) complete and Silver sha256 = Phase 2 sha256 | 2,985/2,985 |
| AB = log10(ScRf/ScSm), 1% sample, finite points | max \|Δ\| = 1.44×10⁻⁷ |
| Spectral axes | 1 (882 pts, 3996.36 → 1199.86 cm⁻¹) |
| Non-finite values (kept as recorded, flagged) | 201 spectra in 61 tiles. All 201 flagged `NONFINITE_VALUES` (0 unflagged). |
| QC flags (informational; values not altered) | `AB_ABOVE_2_5`: 200,925 spectra (6.6%); `AB_BELOW_NEG_0_1`: 14,024 (0.5%) |
| Bronze after load | 21,265 objects, 139,944,980,422 B: unchanged |

## K. Readiness and open items

- **Bronze→Silver for OPUS: READY and loaded.** Re-running `scripts/run_silver_pipeline.sh <label>` is incremental and idempotent: new Bronze tiles only, no duplicates.
- **Sample 261005: excluded.** It has no OPUS originals, and its cubes keep only `reference/0`, so absorbance can't be recovered. **Action:** ask the lab (the operator in the file metadata is Justin Smolen) for the `.0` originals.
- **Not yet in Silver (out of spectral scope):** `*embeds.hdf5` (ML outputs), `BF_refl` / `fluo_refl_HDR` image mosaics, and the `0x40501c00` OPUS block (recorded in `unparsed_blocks_json`).
- **Science follow-up for Gold:** 6.6% of pixel spectra exceed AB 2.5 somewhere on the axis (likely thick or opaque particles or saturation). Gold-layer processing should mask or window these, not Silver.
- **Cost:** the workspace may be billed. Compute used was about 9 short serverless runs plus the 8-minute full load. Check the account's billing usage for actual figures.
- **Silver storage is 120.3 GB (1,609 objects), above my 20–30 GB estimate.** The `spectra` table is about 32 GB of raw float32, which compresses poorly. The rest is the `_parse_stage` working table and its superseded versions from the test, retry and failed runs, which Delta keeps until VACUUM. That's about $2.80/month. **Proposed cleanup (needs approval: deletes data and uses compute):** `TRUNCATE TABLE workspace.ftir_silver._parse_stage`, then `VACUUM` with a short retention on `_parse_stage`. Optionally add `VACUUM` on `spectra` after a retention window. Expected Silver size afterwards: about 35–40 GB.
