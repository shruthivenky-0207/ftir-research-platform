# Phase 6B Metric Definitions

Generated from `dashboard/intelligence/metric_registry.py` (registry ftir_dashboard.metrics/1.0.0). Cards, tables, exports and the Research Copilot all call this registry's `compute()`, so they show identical numbers and substitutions (tests: `tests/dashboard/test_metric_registry.py`, `test_copilot_tools.py::test_metric_explanation_matches_registry_and_quality_page_numbers`).

Scopes are never mixed in one denominator: FULL_SILVER (Phase 4 historical, all 3,056,640 spectra), LOCAL_SLICE (36 deliberately chosen tiles, not representative), SAMPLE, TILE, SPECTRUM, TRIAL_GOLD, UPLOAD, SYNTHETIC.

## Spectrum count (`spectrum_count`)

- **Status:** project rule
- **Measures:** Number of unique spectrum identifiers in the scope.
- **Why:** Every rate below is a share of some population; this is that population's size.
- **Formula:** count(distinct spectrum_id)
- **Units:** count
- **Aggregation:** count over the scope
- **Missing data:** Missing identifiers are not counted.
- **Assumptions:** One spectrum per FPA pixel; identifiers are unique (verified for all of Silver).
- **Limitations:** A pixel count is not a particle count.

## Spectra ready for analysis (`qc_eligible_count`)

- **Status:** experimental (not lab-approved)
- **Measures:** Spectra that pass every QC rule with no flag (status ELIGIBLE).
- **Why:** Only these spectra are used without caveats in downstream analysis.
- **Formula:** count(status == ELIGIBLE)
- **Units:** count
- **Numerator:** ELIGIBLE spectra
- **Aggregation:** count
- **Missing data:** Spectra with missing values are INVALID, never ELIGIBLE.
- **Assumptions:** Project QC rules (ftir_platform.gold.spectral_qc) with the default thresholds unless stated.
- **Limitations:** Thresholds are engineering defaults awaiting lab approval.

## Usable-with-caution rate (`qc_warning_rate`)

- **Status:** experimental (not lab-approved)
- **Measures:** Share of inspected spectra that carry at least one warning flag but are still processed (status WARNING).
- **Why:** Shows how often a researcher must read a caveat before using a spectrum.
- **Formula:** WARNING spectra / all inspected spectra × 100
- **Units:** %
- **Numerator:** spectra with status WARNING
- **Denominator:** all spectra inspected in the scope
- **Aggregation:** ratio of counts
- **Missing data:** Every spectrum receives exactly one status; none are dropped from the denominator.
- **Assumptions:** Project QC rules (ftir_platform.gold.spectral_qc) with the default thresholds unless stated. Statuses are mutually exclusive: INVALID > EXCLUDED > WARNING > ELIGIBLE.
- **Limitations:** Thresholds are engineering defaults awaiting lab approval.

## Not-usable rate (`qc_failed_rate`)

- **Status:** experimental (not lab-approved)
- **Measures:** Share of inspected spectra that failed QC: unusable (INVALID: missing values or flat) or set aside (EXCLUDED: opaque across most of the range).
- **Why:** These spectra are not processed into Gold at all.
- **Formula:** (INVALID + EXCLUDED spectra) / all inspected spectra × 100
- **Units:** %
- **Numerator:** spectra with status INVALID or EXCLUDED
- **Denominator:** all spectra inspected in the scope
- **Aggregation:** ratio of counts
- **Missing data:** Spectra with any missing value count as INVALID.
- **Assumptions:** Project QC rules (ftir_platform.gold.spectral_qc) with the default thresholds unless stated.
- **Limitations:** Thresholds are engineering defaults awaiting lab approval.

## High-absorbance rate (`high_absorbance_rate`)

- **Status:** project rule
- **Measures:** Share of spectra whose strongest absorbance exceeds the high-absorbance threshold.
- **Why:** Above ~2.5 absorbance less than 0.3% of light reaches the detector, so band shapes become unreliable.
- **Formula:** spectra with max(absorbance) > threshold / spectra with at least one finite value × 100
- **Units:** %
- **Numerator:** spectra with max absorbance above the threshold
- **Denominator:** spectra with at least one finite absorbance value
- **Aggregation:** ratio of counts
- **Missing data:** Non-finite points are ignored when taking the maximum; all-missing spectra leave the denominator.
- **Assumptions:** Strict inequality (>).
- **Limitations:** The 6.6% full-Silver figure does not apply to individual samples or tiles.

## Spectra containing missing values (`missing_spectra_rate`)

- **Status:** project rule
- **Measures:** Share of spectra with at least one missing or non-finite (NaN/∞) point.
- **Why:** Such spectra cannot be processed numerically.
- **Formula:** spectra with ≥1 non-finite point / all spectra × 100
- **Units:** %
- **Numerator:** spectra with ≥1 non-finite point
- **Denominator:** all spectra in the scope
- **Aggregation:** ratio of counts
- **Missing data:** Defines missingness itself.
- **Limitations:** Counts spectra, not points: see 'Missing spectral data points'.

## Missing spectral data points (`missing_point_rate`)

- **Status:** project rule
- **Measures:** Share of all individual spectral points that are missing or non-finite.
- **Why:** Separates a few broken spectra from widespread small gaps.
- **Formula:** non-finite points / (spectra × points per spectrum) × 100
- **Units:** %
- **Numerator:** non-finite points
- **Denominator:** all points in the scope
- **Aggregation:** ratio of counts
- **Missing data:** Defines missingness itself.

## Mean absorbance (`mean_absorbance`)

- **Status:** project rule
- **Measures:** Average of all finite absorbance values over the spectra and wavenumber window in scope.
- **Why:** Summarises how strongly the material in scope absorbs in that window.
- **Formula:** sum(finite absorbance values in window) / number of finite values in window
- **Units:** absorbance units
- **Numerator:** sum of finite values
- **Denominator:** number of finite values
- **Aggregation:** mean over spectra × points
- **Missing data:** Non-finite values are excluded from numerator and denominator.
- **Assumptions:** All spectra share one wavenumber axis (verified: single Silver grid).
- **Limitations:** Only defined for absorbance; never mixed with single-channel or transmittance values.

## Maximum absorbance (`max_absorbance`)

- **Status:** project rule
- **Measures:** Largest finite absorbance value in the scope.
- **Why:** Shows whether the detector approached saturation.
- **Formula:** max(finite absorbance values)
- **Units:** absorbance units
- **Aggregation:** maximum
- **Missing data:** Non-finite values are ignored.
- **Limitations:** Dead-pixel placeholder values (≈6) are real stored values and are included; QC marks them INVALID only if flat.

## Signal-to-noise ratio (median) (`snr_median`)

- **Status:** experimental (not lab-approved)
- **Measures:** Median of per-spectrum signal / noise, using the Phase 4 engineering definition.
- **Why:** Low values mean peaks are hard to separate from detector noise.
- **Formula:** median over spectra of [ (max absorbance in 2800–3100 or 1200–1800 cm⁻¹ − median in 1950–2150 cm⁻¹) / (std of 2nd difference in 1950–2150 cm⁻¹ / √6) ]
- **Units:** ratio (no unit)
- **Numerator:** signal (absorbance units)
- **Denominator:** noise (absorbance units)
- **Aggregation:** median of per-spectrum ratios
- **Missing data:** Spectra with zero or undefined noise are excluded.
- **Assumptions:** 1950–2150 cm⁻¹ is assumed band-free for these samples (engineering choice).
- **Limitations:** Not a laboratory-approved noise definition; the quiet window may contain real bands for some materials.

## Baseline drift (median) (`baseline_drift_median`)

- **Status:** experimental (not lab-approved)
- **Measures:** Median difference between the mean absorbance at the high-wavenumber end (3850–3990 cm⁻¹) and the low end (1200–1300 cm⁻¹).
- **Why:** Large drift indicates sloping backgrounds (scattering, thickness) that baseline correction must remove.
- **Formula:** median over spectra of [ mean(AB in 3850–3990) − mean(AB in 1200–1300) ]
- **Units:** absorbance units
- **Aggregation:** median
- **Missing data:** Non-finite values are ignored inside each window.
- **Assumptions:** Both end windows are treated as baseline-only.
- **Limitations:** Experimental definition; real bands at the low end inflate it.

## Peak preservation (`peak_preservation`)

- **Status:** experimental (not lab-approved)
- **Measures:** Share of peaks in the measured spectrum that are still present after preprocessing.
- **Why:** Preprocessing must not erase the features used for identification.
- **Formula:** matched peaks / peaks in measured spectrum × 100 (match window ±2 points = ±6.3 cm⁻¹; peaks need prominence ≥ max(5 × noise, 2% of range))
- **Units:** %
- **Numerator:** matched peaks
- **Denominator:** peaks in the measured spectrum
- **Aggregation:** per spectrum
- **Missing data:** Undefined (not shown) when the measured spectrum has no detectable peaks.
- **Assumptions:** Peak positions compared on the shared native grid.
- **Limitations:** Engineering indicator; peak detection thresholds are not lab-approved.

## Spectral similarity (cosine) (`spectral_similarity`)

- **Status:** project rule
- **Measures:** Cosine of the angle between two spectra on their shared finite points (1 = identical shape).
- **Why:** Quantifies how alike two measured spectra are.
- **Formula:** Σ a·b / (‖a‖ ‖b‖) over points finite in both
- **Units:** no unit (−1 to 1)
- **Numerator:** Σ a·b
- **Denominator:** ‖a‖ ‖b‖
- **Aggregation:** per pair
- **Missing data:** Points missing in either spectrum are excluded.
- **Assumptions:** Same wavenumber grid.
- **Limitations:** A similarity score is NOT a polymer confidence and NOT a probability.

## Sample decoding completeness (`sample_completeness`)

- **Status:** project rule
- **Measures:** Share of the sample's original OPUS files (listed in the Google Drive inventory) that were decoded into Silver.
- **Why:** Shows whether every instrument file of the sample is available for analysis.
- **Formula:** OPUS files decoded into Silver / OPUS (.0) files listed in the Drive inventory × 100
- **Units:** %
- **Numerator:** tiles decoded into Silver
- **Denominator:** OPUS files in the Drive inventory (the expected inventory)
- **Aggregation:** per sample
- **Missing data:** Not defined when the sample has no OPUS files (no expected inventory).
- **Assumptions:** The Drive inventory is the complete expected set of instrument files.
- **Limitations:** Does not judge whether the lab measured every region it intended to.
