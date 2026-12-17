# Phase 6C Final Report: Hyperspectral Explorer, Anomaly Investigator, Preprocessing Sandbox

**Run:** `.venv/bin/streamlit run dashboard/app.py`, then open http://localhost:8501.
**Cost:** no AWS, Databricks, paid API or external model calls. The Databricks App stayed stopped.

## Final verdict: COMPLETE WITH LIMITATIONS

All three features work as one linked workflow and are covered by automated and browser tests. The limitations are scientific, not functional:

- anomaly and preprocessing parameters are not laboratory-approved;
- full-dataset QC can be re-thresholded only for the exact "maximum above threshold" count;
- local language-model wording remains unvalidated (Ollama is not installed).

## Implemented features

### 1. Hyperspectral explorer (upgraded Spatial page)

- **Map:** heatmaps by wavenumber, range average, maximum, QC status, or Silver flag. A *Map interaction* switch chooses between clicking to select a pixel and dragging to draw a region of interest (ROI). ROI sliders are a fallback.
- **Pixel tab:** the spectrum against the tile's spread band, a row waterfall, an exact QC-rule evidence card, and metadata.
- **Neighbourhood tab:**
  - 3×3, 5×5 or 7×7 window; boundaries are handled and missing positions counted;
  - the neighbour median with a 5–95% band;
  - a difference spectrum;
  - RMS difference, the largest difference and its wavenumber, and cosine similarity.
- **ROI tab:**
  - measured and complete counts; unmeasured positions reported;
  - ROI mean and median versus the tile mean and the pixel, with a ±1 SD band;
  - point-wise spread;
  - QC counts under the active rules.
- **Shared state:** pixel, ROI and window size are all written to the shared context, so the sidebar, other pages, copilot and exports stay in step.

### 2. Anomaly investigator (new page)

- **Methods:** robust spectral distance, PCA reconstruction error (fitted on inliers), and spatial neighbourhood deviation.
- **Controls:** threshold, k, window and a shape-only option.
- **Map and table:** a clickable score map and a ranked top-25 table; selecting a row then pressing Inspect selects that pixel.
- **Evidence:** score, robust z, rank, original versus reference, difference spectrum, and the bands contributing to the score.
- **Method comparison:** a three-method table for the pixel, plus tile-wide agreement (Spearman ρ and top-20 overlap).
- **Explanation:** the full mathematics is on the page, and the page links straight to the sandbox.

### 3. Preprocessing sandbox (replaces the preprocessing page)

- **Configurations:** A and B side by side, each with baseline (AsLS or rubber band), λ, p, Savitzky–Golay window and order, and L2 or SNV scaling.
  - Every combination is validated by `GoldConfig.validate()`; invalid ones show the reason.
  - Each shows its `config_id`.
- **Views:** step panels with kept, lost and new peak markers; measured versus A versus B; difference spectra.
- **Ranking:** A, B and the trial Gold configuration, ranked by a metric the researcher picks.
- **Peak table:** positions and relative heights before and after.
- **Peak preservation:** a metric card with "Explain calculation".
- **QC threshold sensitivity:** curves for 1.5–4.0.
- **Export:** JSON with config, id, parameters, lineage, peaks, comparison and arrays.
- Labelled "Experimental … not laboratory-approved Gold" throughout.

### 4. Copilot (8 new tools, 9 new questions, all deterministic and validated)

- **New tools:** `explain_anomaly`, `top_anomalies`, `neighbour_comparison`, `roi_vs_tile`, `smoothing_effect`, `best_preprocessing`, `threshold_impact`. The 6B `compare_preprocessing` tool now handles smoothing too.
- **Questions answered from tools**, each with scope, formula, source, caveats and navigation:
  - Why is this pixel unusual?
  - How does it differ from its neighbors?
  - Show the five most anomalous pixels.
  - What spectral regions contribute to the anomaly?
  - Compare this ROI against the entire tile.
  - What changed after baseline correction?
  - Did smoothing alter important peaks?
  - Which configuration preserves peaks better?
  - How many spectra would this QC threshold exclude?

### Defects found and fixed during 6C

1. **Mixed QC thresholds.** Full-dataset reclassification at a high-absorbance threshold other than 2.5 silently used opaque-spot metrics stored at 2.5. It now refuses, and reports only the exact "maximum above threshold" count (890,441 above 2.0; 200,925 above 2.5, which equals the Silver flag count).
2. **PCA absorbing a strong outlier.** Ordinary PCA absorbed a planted outlier into its own component. Components are now fitted on inliers (≤ 95th percentile of robust distance).
3. **Pixel click under box selection.** A click didn't register while box selection was enabled; the map now has an explicit click/drag mode switch.
4. **Band coverage.** The lowest axis point (1,199.86 cm⁻¹) fell outside every band. Bands now cover the full axis, so contributions sum to 100%.

## Tests

| Gate | Result |
|---|---|
| ruff check / format | pass |
| Offline suite | **275 passed**, 7 deselected (cloud) |
| Dashboard suite | **200 passed** (69 new) |
| Browser walkthrough | **14/14** steps; 0 external requests; 0 console errors |

Details: `reports/phase6c_acceptance_results.md` and `reports/phase6c_browser_validation.md`.

## Measured performance (Apple M5, 16 GB; one 1,024-pixel tile)

| Operation | Time |
|---|---:|
| Tile load | 0.23 s |
| Robust distance | 36 ms |
| PCA (k = 5) | 138 ms |
| Spatial deviation (3×3) | 165 ms |
| ROI statistics, 1,024 pixels | 43 ms |
| Sandbox run | 2 ms |
| Three-configuration comparison | 5 ms |
| 11-threshold sensitivity | 137 ms |
| Full-dataset "above threshold" count | about 1 s (first call, then cached) |
| Exact slice recount at a non-default threshold | about 6 s (first call) |
| Page switches in the browser | 1.9–2.3 s |

Anomaly results are cached per tile and parameters (LRU, 24 entries).

## Scientific limitations

- Anomaly scores are relative to one tile. They are not probabilities, identifications or evidence of microplastics. k, window, threshold and the 95% fit fraction are engineering choices.
- Band names are orientation labels only.
- The methods disagree substantially on some tiles (robust vs PCA ρ ≈ 0.28 on the reference tile). That is expected, because they measure different things, and it is why all three are shown.
- Preprocessing results are experimental. Peak-preservation thresholds are engineering rules, and the choice of method depends on lab questions Q1 and Q2.
- Full-dataset QC at thresholds other than 2.5 is limited to the maximum-absorbance count.
- No physical scale: the pixel pitch is unverified.
- No polymer identification: there is no approved reference library.
- Sample 261005 remains excluded.

## Remaining tasks

- Lab decisions Q1–Q7, which would make some sandbox and anomaly parameters approved defaults.
- Optional: install a small local model (needs approval) to validate the language-model wording path.
- Optional: side-by-side multi-tile maps; anomaly scoring across tiles, which needs a cross-tile comparability decision.
- Optional: refresh the stopped Databricks App bundle (it still holds 6A).

## Files

### New

- `dashboard/intelligence/`: `hyperspectral.py`, `anomaly.py`, `preprocessing_sandbox.py`
- `dashboard/copilot/investigation_tools.py`
- `dashboard/views/anomaly_investigator.py`
- `scripts/phase6c_browser_validation.py`
- `tests/dashboard/`: `test_hyperspectral.py`, `test_anomaly.py`, `test_preprocessing_sandbox.py`, `test_copilot_investigation.py`
- Reports: `reports/phase6c_*.md`, `reports/phase6c_browser_validation.json`, `reports/phase6c_pytest_output.txt`, `reports/phase6c_screenshots/`

### Modified

- `dashboard/app.py`
- `dashboard/views/spatial_explorer.py` (rewritten)
- `dashboard/views/preprocessing_comparison.py` (sandbox; `preview` and `peak_sets` kept)
- `dashboard/components/charts.py` (ROI overlay, click/box modes)
- `dashboard/components/linked_selection.py` (box → ROI)
- `dashboard/intelligence/scientific_context.py` (ROI, window, anomaly settings, smoothing)
- `dashboard/intelligence/calculation_engine.py` (anomaly cache, threshold guard, exact slice recount, `population_above`)
- `dashboard/copilot/tool_registry.py`, `dashboard/copilot/intent_router.py`
- `tests/dashboard/test_no_cloud_calls.py`, `tests/dashboard/test_context_sync.py`
