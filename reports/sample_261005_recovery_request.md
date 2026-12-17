# Sample 261005: Recovery Request and Evidence

**Sample:** `261005_RN0706-4_Snake_after_Boise_Owytee_Rep2` (identifier exactly as stored)
**Status: BLOCKED, pending laboratory data or explanation.** It's excluded from all absorbance-dependent Gold and Phase 5 processing (`UNSUPPORTED_SOURCE`, guard tested).

## Verified contents in Bronze (from the Phase 2 inventory, checksum-verified)

| Item | Value |
|---|---|
| Files / volume | 9,605 files, 86.5 GB |
| Regions | 12 (`…_reg1` to `…_reg12`), plus `subtraction_summary.csv`, `prediction_descriptions.yaml`, `preds/` |
| OPUS `.0` files | **0** (the other samples have 471 and 2,515) |
| FPA cubes `*_FPA_trans.hdf5` | 12 cubes, 33.0 GB (reg1 8.94 GB … reg10 0.66 GB). From the Phase 3 inspection of the cube format: `sample/k` per tile but **only `reference/0`**. Phase 3 also proved on sample 261008 that each tile has its own reference scan, so a cube can't give valid absorbance for tiles k > 0. |
| Per-tile `FPA_trans/*_<k>_standalone.npz` | **3,057 files, 49.5 GB.** Not inspected in Phase 3; found in this session. |

## New evidence: the standalone NPZ files (ONE tile inspected: `…_reg11_0_standalone.npz`)

**Contents:**
- Arrays: `absorbance`, `sample`, `reference` (each 756 × 32 × 32, float64), `wavenumbers`.
- Metadata: date 2026/10/15, time 21:25:44, stage_x / stage_y, npx = npy = 32, ddx = ddy = 5 µm, dxu = WN, `scale_factor` 1.298, lwn.

**Comparison with the OPUS originals:**
- **Grid:** 756 points, 1203–3997 cm⁻¹, ascending, uniform 3.7005 cm⁻¹. The OPUS tiles of the other samples have 882 points at 3.174 cm⁻¹ (descending), so this is a different grid.
- **Per-pixel reference present:** the reference differs from the sample and varies across pixels.
- **Internally consistent:** where both channels are positive (48.5% of points), `absorbance` equals log10(reference/sample) exactly (p99 |Δ| = 2.2e-16).
- **But physically implausible:** 24.6% of `sample` and 24.3% of `reference` values are **negative**, which real single-channel spectra can't be. The median absorbance is 0, and 36.5% of points have |AB| > 3.

**Conclusion (engineering):** these files are a **derived export**, not instrument originals. In this form they don't provide scientifically valid absorbance. Possible explanations, such as a phase or real-part export, a different processing chain, or mis-scaling, **need the lab's explanation**. This is based on one tile; the other 3,056 weren't inspected.

## Request to the laboratory (ready to send; NOT SENT)

**From / To:** shruthi._.venky@tamu.edu (to forward to the lab)

> **Subject:** Sample 261005 (RN0706-4 Snake after Boise Owytee Rep2): original OPUS files needed
>
> Hello,
>
> For sample `261005_RN0706-4_Snake_after_Boise_Owytee_Rep2`, the shared folder contains HDF5 cubes and per-tile `*_standalone.npz` files, but none of the original Bruker OPUS `.0` files that the other two samples include.
> - The cubes store only one reference scan per region, so absorbance can't be recovered for most tiles.
> - The `standalone.npz` files have a different spectral grid (756 points, 3.7 cm⁻¹) and contain negative sample and reference values, so we can't treat them as raw measurements.
>
> Could you please:
> 1. Send the original OPUS `.0` files for all 12 regions (`RN0706-4_Snake_after_Boise_Owytee_Rep2_reg1` … `_reg12`). These are expected in each region's `FPA_trans/` folder, named like `…_reg<N>_<k>.0`, one per tile. There are 3,057 tile NPZ files, which suggests roughly that many tiles.
> 2. If the originals no longer exist, explain how the `*_standalone.npz` files were produced (software, the meaning of `scale_factor`, why values can be negative, why there are 756 points), and whether their `absorbance` is valid.
> 3. Confirm whether the reference scans were acquired per tile, as they were for samples 261008 and 261009.
>
> Thank you!
>
> Shruthi Venkataraman (shruthi._.venky@tamu.edu)

## How recovered files will be handled (existing, tested procedure)

1. **Provenance:** confirm who sent the files and when, plus the source location. Compute SHA-256 at receipt.
2. **Bronze ingestion:** `scripts/migrate_drive_to_s3.py`. Uploads use `If-None-Match`, are checksum-verified and never overwrite (enforced by the Bronze policy).
3. **Silver parsing:** `ftir_platform.opus` with an AB = log10(ScRf/ScSm) identity check per tile, then the idempotent `databricks/silver_opus_pipeline.py` (a compute run needs approval).
4. **Cross-check:** compare against the HDF5 cube `sample/k` (expected bitwise after the vertical flip) and the NPZ files.
5. **Records:** the historical exclusion is preserved in Gold (`UNSUPPORTED_SOURCE`) and lifted only by a new, versioned QC policy.
6. **This doesn't block the other two samples.**
