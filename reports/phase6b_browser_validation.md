# Phase 6B Browser Validation

Executed with `scripts/phase6b_browser_validation.py` (Playwright, headless Chromium) against the live local app at http://localhost:8501 on 2026-11-10. Raw results: `reports/phase6b_browser_validation.json`; screenshots: `reports/phase6b_screenshots/`.

**Result: 15/15 checks passed.** External (non-localhost) requests: 0. Browser console errors: 0.

| # | Check | Result | Detail |
|---|---|---|---|
| 1 | Application loads | PASS | 6.2s to first render |
| 2 | All pages render (10 incl. copilot + glossary) | PASS |  |
| 3 | Sample search works | PASS | query 'Owytee' -> sample 261005 |
| 4 | Sample selection propagates to context bar | PASS | 🎯 Active context: Data Local Silver slice Sample 261008 Tile eb4f09c680ad… Pixel Row 16 · Column 16 Channel absorbance QC limit absorbance > |
| 5 | Tile selection propagates (search → Open tile → sidebar + context) | PASS |  |
| 6 | Clicking a map pixel selects it and shows its spectrum | PASS | 🎯 Active context: Data Local Silver slice Sample 261008 Tile eb4f09c680ad… Pixel Row 6 · Column 20 Channel absorbance QC limit absorbance >  |
| 7 | KPI 'Explain calculation' shows formula + substitution | PASS | What it measures. Share of inspected spectra that carry at least one warning flag but are still processed (status WARNIN |
| 8 | Metrics update with the QC threshold slider (2.5 → 2.0) | PASS |  absorbance > 2 |
| 9 | Copilot answers a real metadata question | PASS |  |
| 10 | Copilot explains a calculated metric with substitution | PASS |  |
| 11 | Copilot declines unsupported polymer identification | PASS |  |
| 12 | Uploaded real OPUS tile validates and is exposed to the copilot | PASS |  |
| 13 | Local export works (comparison CSV header + research summary JSON) | PASS | # sample: upload:0b5bc1dab1da / active tile sha256: upload:0b5bc1dab1da / selected pixel: Row 6 Colu |
| 14 | No external network requests | PASS | 0 external: [] |
| 15 | Existing functionality still operational (provenance, glossary, no exceptions, no console errors) | PASS | console errors: [] |

## Defects found by browser validation and fixed

1. **Context bar lagged one interaction** (it was drawn before the page updated the context; the QC slider showed 2.5 after moving to 2.0). Fixed: the bar is filled after the page renders (`dashboard/app.py`).
2. **Uploaded file not offered in the sidebar until a second interaction.** Fixed: one `st.rerun()` when a new file fingerprint arrives (`dashboard/views/sample_upload.py`).
3. Harness-only: map click coordinates must use Plotly's axis offset (square-pixel constraint narrows the plot).

## Notes
- Check 6 clicks the real heatmap at Row 6 · Column 20 and verifies the sidebar context and the pixel detail table both switch to that pixel.
- Check 12 uploads the real OPUS tile `dashboard/demo_samples/REAL_opus_tile_RN0706-5_Rep1_reg11_0.0`, switches the sidebar to it, and asks the copilot about it (answer: temporary upload, not project data).
- The server must be restarted after code changes (file watching is not reloading modules in this configuration).
