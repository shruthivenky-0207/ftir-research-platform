# Phase 4C: Validation of Gold vs Silver

Evidence: `reports/phase4_gold_validation.json` (`scripts/gold_validate.py`), `reports/phase4_benchmark.json`, `reports/phase4_figures/overlays_by_stratum.png`, `reports/phase4_test_results.xml`.

## A. Engineering validation: PASS (10/10, on the 36,864-spectrum pilot, `C_asls_l2`)

| Check | Result |
|---|---|
| Every input has exactly one QC row | ✅ 36,864 |
| processed + exceptions = inputs, mutually exclusive | ✅ 36,800 + 64 |
| No duplicate business keys | ✅ 0 |
| Lineage complete (Gold → Silver v5/v4 → Bronze URI and version → Drive id) | ✅ 0 missing |
| Processed outputs finite | ✅ 0 non-finite |
| L2 norm = 1 | ✅ (atol 1e-5, float32) |
| Exceptions carry structured reasons | ✅ INVALID 43, EXCLUDED 21 |
| Run committed | ✅ |
| **Bitwise identical** after crash + resume vs uninterrupted run | ✅ 36,800 spectra |
| Silver unchanged (latest versions still spectra 5, opus_tiles 4, quarantine 3) | ✅ |

**Reproducibility:**
- **Same environment:** repeated processing is **exactly** identical (tests `test_deterministic_repeat_exact` and `bitwise_identical_after_crash_and_resume`).
- **Across environments** (other numpy, scipy or BLAS builds): the tolerance isn't established yet. Proposed: |Δ| ≤ 1e-6 on L2-normalized intensities. Run versions are recorded in `gold_processing_runs.dependencies`.

**Numerical stability** (tests): NaN/inf input → INVALID; constant / zero / zero-norm / near-empty input → INVALID or FAILED with a reason and no inf; extreme absorbance → EXCLUDED or WARNING; irregular or duplicate axis → INVALID_AXIS; Savitzky–Golay refused on non-uniform axes.

## B. Scientific indicators: engineering tolerances met, scientific acceptance PENDING

Comparing raw Silver absorbance with the processed spectrum on 4,000 sampled pilot spectra. Peaks are detected with prominence ≥ max(5 × noise, 2% of peak-to-peak) and matched within ±2 grid points (6.35 cm⁻¹, below the 8 cm⁻¹ resolution).

| Indicator | Value | Engineering tolerance | Status |
|---|---:|---:|---|
| Clear-peak loss rate (peaks ≥ 2× detection threshold) | **0.78%** (1,324 / 169,793) | ≤ 2% | within |
| Median relative-prominence change (matched peaks) | 0.011 | ≤ 0.05 | within |
| p95 / max position shift of matched peaks | 6.35 / 6.35 cm⁻¹ | ≤ 6.35 | within, **but bounded by the matching window, so weak evidence** |
| Spectra with ≥ 1 lost peak (any prominence) | 60.4% | (reported only) | see diagnosis |
| Mean new peaks per spectrum | 7.2 | (reported only) | threshold effect |

**Diagnosis of "lost" peaks** (1,500 spectra, 93,217 raw peaks):
- **AsLS** loses 2.8% of raw peaks. **80% of those are marginal** (< 2× threshold), mostly in the low-signal **1800–2700 cm⁻¹** region. Among clear peaks the loss is **0.8%**.
- **Rubber-band** loses 1.4% overall and 0.6% of clear peaks.
- **In both methods,** lost peaks are broader than kept ones (median FWHM 23–26 vs 12 cm⁻¹), so the residual risk is **broad bands**.

**What these tolerances are:** they are engineering choices (2 grid points is below the instrument resolution; 2% clear-peak loss; 5% prominence change). **They are not scientifically established**, and they become a scientific acceptance gate only after laboratory review.

## C. Overlays (`reports/phase4_figures/overlays_by_stratum.png`)

Seven examples (clean, random, negative-AB tile, high-AB tile, non-finite tile, excluded broadband, high-AB warning) with the Silver spectrum, both baselines and the processed results. They include **problem cases**:
- AsLS cutting into the broad 3400 cm⁻¹ band.
- An AsLS step at the 1200–1250 cm⁻¹ edge.
- Noise amplification on a near-empty pixel after normalization.

## D. Questions for the laboratory team (required before scientific acceptance)

1. **Water / matrix:** the dominant high-absorbance feature is a broad 3100–3700 cm⁻¹ band with a ~1640 cm⁻¹ companion. Is this water (wet sample or filter) or a hydrated substrate? Should it be suppressed (AsLS-like) or preserved (rubber-band)?
2. **Substrate / filter:** which filter material was used (for example, alumina/Anodisc)? The steep rise below ~1250 cm⁻¹ and the elevated absorbance floor (median minimum AB 0.63) suggest a strongly absorbing substrate. Should 1199–1250 cm⁻¹ be excluded from matching?
3. **High-absorbance threshold:** 2.5 AU flags 6.6% of spectra; 2.0 would flag 29.1% and 3.0 only 0.25%. What's the defensible limit for this LUMOS-II FPA?
4. **Dead pixels:** 201 pixels have AB = 6.0 with a NaN sample channel. Please confirm this is the instrument's dead-pixel fill.
5. **Background pixels:** how should empty background pixels be identified (minimum signal, segmentation masks from the `embeds` / brightfield data) before normalization?
6. **Water vapour:** is a reference water-vapour spectrum available for this instrument, to enable a valid vapour flag and correction?
7. **Reference library:** which polymer reference spectra (same instrument and mode) can validate preprocessing for identification in Phase 5?
