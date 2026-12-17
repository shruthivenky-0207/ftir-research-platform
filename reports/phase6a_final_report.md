# Phase 6A Final Report: FTIR Lab Explorer (local, zero incremental cloud cost)

**Window:** 2026-11-10 from 01:42:29 UTC, about 10 minutes of monotonic execution time measured. **Status: working local dashboard, tested.**

## Pages completed (7/7)
Sample overview · Spectral explorer · Pixel & spatial explorer · Quality control · Preprocessing comparison · Sample upload · Data provenance.

**Files:**
- App: `dashboard/app.py`.
- Views: `dashboard/views/*.py`. The folder is named `views/` because Streamlit auto-hijacks a `pages/` folder.
- Components: `dashboard/components/{charts,filters,metrics}.py`.
- Data layer: `dashboard/data/{local_loader,spectral_adapter,sample_validator}.py`.
- Supporting files: `dashboard/README.md`, `dashboard/requirements.txt`, `.streamlit/config.toml`.
- Tests: `tests/dashboard/` (6 test files + conftest).

## Data used: REAL
- **Spectra:** 36,864 real Silver pixel spectra (36 tiles, two samples) from the local read-only extract `data/gold/pilot_silver.parquet`.
- **QC:** whole-dataset QC from local Phase 4 measurements on all 3,056,640 spectra.
- **Gold:** local Gold pilot (labelled not lab-approved).
- **Lineage:** local tile lineage.
- **Upload demo:** a real OPUS tile.
- **Synthetic data:** a single clearly labelled fixture CSV, used only to test the CSV path; it's never shown as lab data.

## Tests (captured)
| Run | Exit | Result |
|---|---|---|
| `pytest tests/dashboard/` (`reports/phase6a_pytest_output.txt`) | 0 | **38 passed**, 0 failed / skipped / errors |
| Full offline suite (`reports/phase6a_full_offline_pytest_output.txt`) | 0 | **113 passed**, 7 deselected (live cloud tests not run) |
| Streamlit startup (`test_20` + manual) | — | health `ok`; clean shutdown verified |
| Browser walkthrough (Playwright, local Chromium) | — | 7/7 pages, 0 exceptions; real OPUS upload OK; **0 non-localhost requests**; screenshots in `reports/phase6a_screenshots/` |

## No billable cloud operations
**Code:**
- No dashboard file imports boto3, botocore, the Databricks SDK, s3fs or the project's AWS client modules (checked by a test).
- All reads are local files.

**Runtime:**
- All 7 pages ran under a socket guard that fails on any non-loopback connection. **0 attempts.**
- The pages also ran with AWS/Databricks environment variables removed and config files missing.
- The browser made 0 external requests.

**Commands:** no AWS or Databricks CLI command was run during Phase 6A. The only network use was installing streamlit, plotly and playwright from PyPI, which is not AWS or Databricks.

**Caveat:** this is zero *incremental* cloud cost from this work. Existing S3 storage and Databricks storage charges continue as before.

## Known missing functionality
- Clicking directly on a heatmap pixel isn't implemented; selection is by row/col inputs.
- There's no persistent mode for exploring across multiple uploaded files (one upload at a time).
- HDF5 and NPZ imports are deliberately unsupported.
- No polymer identification.
- Gold comparison is available only for the 36 pilot tiles.

## Scientific limitations shown in the app
- Exploratory thresholds and preprocessing are labelled as not lab-approved.
- The 6.6% high-absorbance rate is labelled as whole-dataset historical context.
- The heatmap isn't a segmentation.
- Sample 261005 is excluded (no validated absorbance).
- The pilot coverage is disclosed (36,864 / 3,056,640).

## Tomorrow's sample
Run `.venv/bin/streamlit run dashboard/app.py`, open **Sample upload**, and drop in the OPUS `.0` (best) or a CSV/TXT/Parquet with a wavenumber column. If the file doesn't state absorbance or transmittance, choose it in the selector first. Download the JSON/Markdown summary from the same page. Full guide: `reports/phase6a_demo_readiness.md`.
