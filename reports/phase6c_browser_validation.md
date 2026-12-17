# Phase 6C Browser Validation

Executed with `scripts/phase6c_browser_validation.py` (Playwright, headless Chromium) against the live local app at http://localhost:8501. Raw results: `reports/phase6c_browser_validation.json`; screenshots: `reports/phase6c_screenshots/`.

**Result: 14/14 steps passed.** External (non-localhost) requests: 0. Browser console errors: 0.

Workflow: select sample → select tile → click pixel → drag ROI → neighbourhood → detect anomalies → switch method → inspect top anomaly → preprocessing → export → copilot → export summary → regression over the other pages.

| # | Step | Result | Observed |
|---|---|---|---|
| 1 | Select sample (sidebar) → context | PASS | 🎯 Active context: Data Local Silver slice Sample 261009 Tile c28696413996… Pixel Row 16 · Column 16 Channel absorbance QC limit absorbance > 2.5 ROI r |
| 2 | Select tile (sidebar) → context tile changes | PASS | 🎯 Active context: Data Local Silver slice Sample 261009 Tile 9b33588843fe… Pixel Row 16 · Column 16 Channel absorbance QC limit absorbance > 2.5 ROI r |
| 3 | Click pixel → spectrum, QC flags, metadata | PASS | 🎯 Active context: Data Local Silver slice Sample 261009 Tile 9b33588843fe… Pixel Row 9 · Column 21 Channel absorbance QC limit absorbance > 2.5 ROI ro |
| 4 | Drag box → ROI (rows 2–10 × cols 3–12) with statistics | PASS | 🎯 Active context: Data Local Silver slice Sample 261009 Tile 9b33588843fe… Pixel Row 9 · Column 21 Channel absorbance QC limit absorbance > 2.5 ROI ro |
| 5 | Neighbourhood comparison (3×3) for the clicked pixel | PASS |  |
| 6 | Detect anomalies (robust distance map + ranked table) | PASS | he camera)

57 of 1024 scored pixels flagged (robust z > 3.5); 0 not s |
| 7 | Switch method to PCA (parameters recomputed) | PASS | components fitted on 972 of 1024 complete spectra (robust distance ≤ 95th percentile) expl |
| 8 | Inspect top anomaly → evidence (original vs reference, difference, bands, 3-method table) | PASS | Row 7 · Column 9 |
| 9 | Preprocessing: toggle smoothing on A → new config id, comparison table, sensitivity chart | PASS | 425dbee2f7294d6f → 858162b1fd390db9 |
| 10 | Export sandbox result (config, lineage, label) | PASS | config 858162b1fd390db9, spectrum e5cf8713a294913550f8… |
| 11 | Copilot answers 6C questions from shared state (and declines polymer ID) | PASS | 6 questions |
| 12 | Export research summary (context incl. ROI and anomaly settings) | PASS | {"roi": [2, 10, 3, 12], "anomaly_method": "pca", "pixel_row": 7, "pixel_col": 9} |
| 13 | Existing pages still render without exceptions | PASS | [] |
| 14 | No external network requests; no console errors | PASS | 0 external, 0 console errors [] |

Page switch times (seconds, including render): Hyperspectral explorer 2.22, Anomaly investigator 1.96, Preprocessing sandbox 1.94, Research copilot 1.96, Research overview 1.95, Sample intelligence 1.95, Spectral laboratory 1.93, Quality intelligence 1.93, Data provenance 2.08, Sample import 1.93, Glossary 1.93

## Defects found during the walkthrough and fixed

1. **Pixel click did not register when box selection was enabled.** Streamlit sets Plotly's `clickmode` to `event` when box selection is enabled, so a single click never became a selection. Fixed with an explicit *Map interaction* switch: *Click to select a pixel* or *Drag to draw a region of interest*. Both are verified (steps 3 and 4).
2. Harness-only fixes: `st.toggle` renders as `stCheckbox`; copilot history is newest-first; dataframe text is drawn on a canvas, so the check uses the surrounding labels.

## Notes
- Step 4 draws a real box from cell (2, 3) to (10, 12) and verifies that the ROI is exactly rows 2–10 × columns 3–12 in the shared context, the ROI tab and the exported research summary (step 12).
- Step 8 selects the top row of the ranked PCA table and verifies that the evidence section switches to that exact pixel.
- Step 11 asks six questions. The copilot answers from the shared state (pixel, ROI, smoothing, threshold 2.0) and declines polymer identification.
