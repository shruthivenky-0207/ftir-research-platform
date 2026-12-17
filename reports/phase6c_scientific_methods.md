# Phase 6C Scientific Methods

All methods run locally on measured Silver absorbance (local 36-tile slice) or on an uploaded file. Source arrays are write-protected and every function copies its input. Code is under `dashboard/intelligence/`.

## 1. Hyperspectral geometry (`hyperspectral.py`)

**Pixel position**
- The index grid is built from the recorded `pixel_row` and `pixel_col`, never from record order. Row 0 is at the top, as recorded.
- Unmeasured positions are −1 and are never filled.
- Verified on a real tile: Row 12 · Column 24 has `pixel_index = 12·32 + 24`.

**Region of interest (ROI)**
- A rectangular, inclusive range of rows and columns in recorded coordinates.
- It is clipped to the image, and the number of unmeasured positions is reported.

**Neighbourhood**
- A w × w window (w ∈ {3, 5, 7}) centred on the pixel, excluding the centre.
- At an edge it keeps only positions inside the image; for example a corner pixel has 3, 8 or 15 neighbours. The number of missing positions is reported.

**Group statistics**
- Computed over complete spectra only: point-wise mean, median, sample SD (ddof = 1), and 5th/95th percentiles.
- Also reported: mean of all values, maximum, and the median point-wise SD.
- QC status counts use the active rules, recomputed from the spectra.

**Pixel versus group**
- Difference = pixel − point-wise group median.
- RMS difference = √(mean of difference²).
- Also reported: the largest absolute difference and its wavenumber, and the cosine similarity.

## 2. Spectral anomaly scores (`anomaly.py`)

**Population.** All complete spectra of one tile: same OPUS file and the same validated 882-point axis. Spectra with any missing value are reported as *not scored*. An optional *shape only* mode divides each spectrum by its L2 norm before scoring.

**Robust scale.** Per wavenumber j: m_j = median, s_j = 1.4826 · MAD_j, floored at 10⁻⁶ × the median |value| of the tile.

**1. Robust spectral distance**
- z_ij = (y_ij − m_j) / s_j.
- score_i = √(mean_j z_ij²). About 1 means a typical pixel.

**2. PCA reconstruction error**
- The mean and k components are fitted by SVD on the **inlier** spectra: robust distance ≤ the 95th percentile.
- Every spectrum is then reconstructed.
- score_i = RMS residual_i ÷ the median RMS residual of the fitted spectra.
- *Why inliers:* a test with a single planted outlier showed that ordinary PCA absorbs a strong outlier into its own component, which gives it a low reconstruction error. The fix was found by test and documented in the code.

**3. Spatial neighbourhood deviation**
- Reference = point-wise median of the complete neighbours in a w × w window. Pixels with fewer than 3 complete neighbours are not scored.
- z_ij = (y_ij − ref_ij) / s_j.
- score = RMS of z.

**Flagging**
- Robust z of the score: (score − median) / (1.4826 · MAD) > threshold.
- The threshold is set by a slider (default 3.5).

**Ranking**
- Score descending; ties broken by pixel index (deterministic, tested).

**Band contribution**
- The share of Σ_j z_ij² (or of the squared scaled residual) falling in each of nine wavenumber bands. The bands cover 1,150–4,000 cm⁻¹, so the shares sum to 100% (tested).
- Band names are conventional orientation labels only.

**Method agreement**
- Spearman rank correlation of the scores, and overlap of the top-20 sets.
- On the reference tile `RN0706-5_Rep1_reg4_7`:
  - robust vs PCA: ρ ≈ 0.28;
  - PCA vs spatial: ρ ≈ 0.89.
- So the methods capture different notions of "unusual", which is why all three are shown.

**Interpretation limit.** A score measures how different a spectrum is from its tile population. It is **not a probability, not a material identification and not evidence of microplastics**. Parameters (k, w, threshold, 95% fit fraction) are engineering choices, not laboratory-approved.

## 3. Preprocessing sandbox (`preprocessing_sandbox.py`)

**Steps**
1. Baseline: none, AsLS (λ, p, 10 iterations), or rubber band. Uses `ftir_platform.gold.baseline`.
2. Optional Savitzky–Golay smoothing (`scipy.signal.savgol_filter`, mode "interp").
3. Normalisation: none, L2 or SNV. Uses `ftir_platform.gold.normalization`.

**Configuration**
- Every configuration is a `GoldConfig`, validated by `GoldConfig.validate()`:
  - odd window, 5 ≤ window ≤ 44;
  - polyorder < window − 1;
  - 0 < p < 0.5 and λ > 0;
  - known method names only.
- It is identified by `config_id` (SHA-256 of the canonical parameters).
- The sandbox reproduces the trial Gold id **425dbee2f7294d6f** exactly (tested).

**Peak preservation (`ftir_platform.gold.preprocessing`)**
- Peaks are local maxima with prominence ≥ max(5 × quiet-region noise, 2% of the range).
- "Clear" peaks have prominence ≥ 2 × that threshold.
- Peaks are matched within ±2 grid points (±6.3 cm⁻¹, below the 8 cm⁻¹ resolution).
- Reported: kept, lost, clear lost, new, largest shift, and the median change in relative prominence.
- The peak table lists each peak's position and relative height before and after, consistent with these counts (tested).

**Configuration ranking**
- The researcher picks the metric: fewest clear peaks lost, highest share kept, smallest shift, or smallest change in relative height.
- Ties fall to secondary metrics, then config id. The ranking is independent of input order (tested).

**Overlay**
- The processed curve is rescaled linearly to the measured range for display only. Positions and relative heights are unchanged.

**Numerical stability**
- All 18 combinations (3 baselines × 2 smoothing settings × 3 normalisations) give finite output and leave the source unchanged.
- L2 output has norm 1; SNV output has mean 0 and SD 1 (tested).

## 4. QC threshold sensitivity

**Tile and slice**
- Per-spectrum metrics are **recomputed from the spectra** at each threshold, then `classify()` is applied.
- Result is exact; it equals `tile_qc` for 2.0, 2.5 and 3.0 (tested).

**Full Silver**
- The stored Phase 4 metrics `frac_above_high` and `noise_saturated` were measured at **2.5**, so the full-population per-tile reclassification now **refuses** any other high-absorbance threshold.
- At other thresholds the copilot reports only the exact count of spectra whose stored maximum absorbance exceeds the threshold, for example **890,441 of 3,056,640 above 2.0** (29.13%). This agrees with the decision package's 29.1%.
- At 2.5 the count is 200,925, which equals the Silver `AB_ABOVE_2_5` flag count.
- This was a defect found during 6C: the 6B copilot could have re-classified with mixed thresholds. It is now fixed and tested.
