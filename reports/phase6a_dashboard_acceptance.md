# Phase 6A: Dashboard Acceptance Results

**Captured runs:**
- `.venv/bin/python -m pytest tests/dashboard/ -q -p no:cacheprovider --durations=5 > reports/phase6a_pytest_output.txt 2>&1`: **exit 0, 38 passed, 0 failed, 0 skipped, 0 errors** (6.74 s, final run after the config change).
- Full offline regression: `reports/phase6a_full_offline_pytest_output.txt`, **exit 0, 113 passed, 7 deselected** (live-cloud tests, not run).

| # | Requirement | Evidence | Status |
|---|---|---|---|
| 1 | App imports | `test_01_app_modules_import` (12 modules) | PASS |
| 2 | Local sample loading | `test_02_local_real_tile_loads` (36,864 rows / 36 tiles; tile 1024×882, VERIFIED_REAL, absorbance) | PASS |
| 3 | Invalid file rejection | `test_03_invalid_files_rejected` ×5 (hdf5, npz, docx, empty, non-numeric) + `test_03b` (real truncated OPUS gives `NO_SPECTRAL_DATA`) | PASS |
| 4 | Wavenumber axis | `test_04_axis_handling`; `test_09` checks the reversed x-axis | PASS |
| 5 | Absorbance/transmittance labelling | `test_05` (header-detected, unknown, user-declared) | PASS |
| 6 | Missing values | `test_06` (flagged, not dropped) | PASS |
| 7 | Empty samples | `test_07` | PASS |
| 8 | Constant spectra | `test_08` | PASS |
| 9 | Spectral comparison | `test_09` (overlay values identical to input) | PASS |
| 10 | Pixel coordinate mapping | `test_10` (grid from row/col; order-independent; missing stays NaN), heatmap row 0 at top | PASS |
| 11 | QC flag display | `test_11` (real Silver flags) | PASS |
| 12 | Threshold exploration | `test_12` (counts change; nothing removed or written) | PASS |
| 13 | Original data unchanged | `test_13` (read-only arrays; preview leaves input identical) | PASS |
| 14 | Local export | `test_14` (summary content and disclaimer; no probability) | PASS |
| 15 | Synthetic clearly labelled | `test_15` (provenance label; file header) | PASS |
| 16 | No cloud credentials needed | `test_16_to_19…` ×7 pages with AWS_*/DATABRICKS_* removed and config files pointed to nonexistent paths | PASS |
| 17 | No Databricks jobs | ×7 pages under a socket guard: 0 non-loopback connections; no Databricks SDK in dashboard code | PASS |
| 18 | No AWS calls | same guard; no boto3/botocore/s3 in dashboard code | PASS |
| 19 | No external upload | config: localhost bind, telemetry off, Deploy hidden; browser run: **0 non-localhost requests** | PASS |
| 20 | Starts locally | `test_20`: `streamlit run` health endpoint "ok", then a clean terminate | PASS |

**Browser verification (executed with Playwright + local Chromium against `streamlit run`, port 8601):**
- **Pages:** all 7 rendered with 0 exceptions. Plotly charts: spectral 2, spatial 2, QC 3, preprocessing 2.
- **Upload:** the real OPUS file showed the success banner, 2 charts and 0 exceptions.
- **Network:** 0 non-localhost requests.
- **Shutdown:** the server stopped cleanly (port closed).
- **Deploy button:** re-run on port 8602 confirmed it isn't visible.
- **Screenshots:** `reports/phase6a_screenshots/`.

**Not tested:** extended manual interaction such as drag-zooming and every widget combination; multi-user use; files larger than 250 MB (rejected by design).
