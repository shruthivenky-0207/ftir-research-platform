---
name: ftir-scientific-data
description: FTIR spectroscopy domain knowledge for microplastics - instrument file formats (OMNIC .spa/.spg, Bruker OPUS .0/.1, JCAMP-DX .jdx/.dx, GRAMS .spc, CSV), spectral metadata, wavenumber/intensity handling, absorbance vs transmittance conversion, spectral QC, and reproducibility. Use when parsing, validating, transforming or interpreting FTIR spectra.
---

# FTIR Scientific Data

## Formats (identify by extension AND magic bytes. Never trust the extension alone.)
| Format | Ext | Notes |
|---|---|---|
| Thermo OMNIC | `.spa` (single), `.spg` (group) | binary; parse with `spectrochempy` or a vetted reader |
| Bruker OPUS | `.0`, `.1`, ... | binary blocks (AB, ScSm, ScRf); `brukeropusreader` |
| JCAMP-DX | `.jdx`, `.dx` | text; `##XUNITS`, `##YUNITS`, `##XFACTOR/YFACTOR`, compressed forms (DIF/SQZ) |
| GRAMS/Galactic | `.spc` | binary; `spc-spectra` |
| Delimited | `.csv`, `.txt`, `.xlsx` | confirm column meaning, units, header rows and decimal separator with the lab |
Parser libraries are a **later approved phase**. Add them only with approval and pin their versions.

## Riverbed dataset facts (verified on real files 2026-11-09)
- `.0` = Bruker LUMOS-II FPA tiles: 32x32 px, 882 pts 3996.36->1199.86 cm^-1 (descending), 8 cm^-1, 3 scans, ZnSe, transmission, B3 apodization.
- OPUS multi-spectrum 3-D blocks: header (0, n_spectra, first_offset=64024, data_size=NPT*4, subheader=152); stride = data+subheader.
- Block codes (low 16 bits): 0x0407 ScSm, 0x040B ScRf, 0x100F AB; param block = type|0x10. Proven: AB == log10(ScRf/ScSm) (<2e-7).
- Each tile has ITS OWN reference scan. `*_FPA_trans.hdf5` cubes = lossless float64 repack of ScSm (vertically flipped) but keep ONLY reference/0 -> absorbance not recoverable from cubes for tiles k>0.
- `*embeds.hdf5` = ML outputs; `BF_refl`/`fluo_refl_HDR` = RGB image mosaics (not spectra).
- Do not trust OPUS MXY/MNY params for range checks (one AB param block reported 138.9 vs data max 0.43) - compute stats from data.

## Phase 4 profile findings (all 3,056,640 Silver spectra)
- 6.57% have max AB > 2.5, but only ~2 of 882 points exceed it; 89% peak at 3100-3700 cm^-1 (O-H) with a ~1640 companion, i.e. likely water or a hydrated matrix, not detector saturation. Very threshold-sensitive (29% > 2.0).
- 201 dead pixels: AB constant 6.0 (fill) with a NaN sample channel -> INVALID.
- Median min AB 0.63 (elevated floor, likely substrate). Steep rise below ~1250 cm^-1 (substrate edge).
- SG smoothing (7 pt = 22 cm^-1) destroys peaks at 8 cm^-1 resolution. AsLS (1e6, 0.001) cuts into broad O-H bands; rubber-band preserves them.
- Water-vapour ratio tests fail here (polymer bands at 1450-1750; FPA noise rises at 3700-3900). A reference vapour spectrum is needed.

## Canonical representation (Silver)
- `wavenumber` in **cm^-1**. Silver keeps the **instrument's original order** (descending for OPUS: FXV->LXV) so arrays are byte-faithful; store FXV/LXV/NPT and derive the axis as `linspace(FXV, LXV, NPT)`. Re-ordering belongs to Gold.
- `intensity` float64 plus `y_unit` in {`absorbance`, `transmittance_pct`, `transmittance_frac`, `reflectance`, `kubelka_munk`, `single_beam`}.
- Metadata: sample_id, measurement_id, instrument, accessory (ATR crystal: diamond/ZnSe/Ge), mode (ATR/transmission/reflectance), resolution (cm^-1), n_scans, apodization, range, acquisition time, operator, background ref, and the source file sha256.

## Conversions (always keep the raw values. Derive new columns, never overwrite.)
- %T -> A: `A = 2 - log10(%T)`; fraction T -> A: `A = -log10(T)`. Clip T<=0 and flag it, never silently drop.
- Do not apply ATR correction, baseline correction, smoothing or normalization in Silver. Those belong in Gold features, with parameters recorded.

## QC checks
- Wavenumber is monotonic with no duplicates, sits within about 350-8000 cm^-1, and the typical mid-IR range is 4000-400 (ATR diamond about 4000-650).
- Spacing is consistent with the stated resolution. Point count is plausible.
- No NaN or inf. Flag absorbance > about 2.5 (saturation), heavy negative absorbance (bad background), and flat or zero spectra.
- Atmospheric artifacts: CO2 at about 2350 cm^-1 and H2O at about 3500-4000 and 1300-1900 cm^-1 should be flagged, not removed.
- Infer the unit: values in 0-100 with a high baseline suggest %T, while a low baseline with peaks up suggests absorbance. Confirm against the file metadata.

## Microplastics context
Key polymer bands for sanity checks: PE 2915/2848/1472/719, PP 2950/2915/1376/1167, PS 3025/1601/1492/698, PET 1715/1240/1095/723, PA 3300/1635/1540, PVC 1425/1250/690. Library matching (Pearson/HQI) is a Gold-layer task.

## Reproducibility
Record the parser name and version, conversion params, and the code git SHA on every derived row. Processing must be deterministic for the same input sha256.
