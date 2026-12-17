# Phase 6C Acceptance Results

## Test runs

| Gate | Command | Result |
|---|---|---|
| Lint | `.venv/bin/ruff check . && .venv/bin/ruff format --check .` | all checks passed |
| Offline suite | `.venv/bin/pytest -q -m "not cloud"` | **275 passed**, 7 deselected (cloud) — `reports/phase6c_pytest_output.txt` |
| Dashboard suite | `.venv/bin/pytest tests/dashboard -q` | **200 passed** (131 before 6C + 69 new) |
| Browser walkthrough | `scripts/phase6c_browser_validation.py` | **14/14**; 0 external requests; 0 console errors |

The 69 new dashboard tests:

| File | Tests |
|---|---:|
| `test_hyperspectral.py` | 11 |
| `test_anomaly.py` | 10 |
| `test_preprocessing_sandbox.py` | 31 |
| `test_copilot_investigation.py` | 16 |
| `test_no_cloud_calls.py` (new anomaly page) | 1 |

## Required test areas

| Area | Tests |
|---|---|
| Pixel-to-spectrum accuracy | coordinates, not order (shuffled fixture); real tile `pixel_index = 12·32 + 24` |
| ROI boundaries and statistics | clipping beyond image; inclusive bounds; unmeasured count; exact mean, median and SD |
| Neighbourhood selection | corner 3/8/15 neighbours for 3×3/5×5/7×7; interior values; even size rejected |
| PCA and robust scoring | planted outlier ranks first and is flagged by all three methods; robust formula reproduced independently; contributions sum to p·score² |
| Deterministic rankings | repeated runs identical; tie-break by index; config ranking independent of input order |
| Threshold sensitivity | equals `tile_qc` at 2.0 / 2.5 / 3.0; monotone; full population refuses non-2.5 thresholds; 200,925 = Silver flag count |
| Preprocessing stability | 18 combinations finite; L2 norm 1; SNV mean 0 and SD 1; invalid combinations rejected; missing values refused |
| Peak preservation | identity config keeps 100%; peak table consistent with counts; trial Gold config id reproduced |
| Original data immutability | anomaly and sandbox inputs unchanged; tile arrays write-protected (6B tests retained) |
| Shared dashboard and chatbot state | copilot method follows `anomaly_method`; ROI missing → asks for a box; browser steps 1–4 and 12 |
| No external requests | all pages, including the anomaly page, under the network-blocking fixture; browser shows 0 external requests |
| No unsupported conclusions | anomaly answers carry the "not probabilities" caveat; no polymer terms; polymer question declined |

## Feature acceptance

| Requirement | Evidence | Status |
|---|---|---|
| Pixel or region updates spectra, statistics, QC and copilot without mismatch | browser steps 3–5, 12; `test_copilot_investigation` numbers equal module outputs | COMPLETE AND VERIFIED |
| Every flagged anomaly has a reproducible score, documented method, correct source spectrum and evidence | formula test, ranking tests, evidence view (step 8), methods report | COMPLETE AND VERIFIED |
| Change parameters, inspect effects, compare configurations, export reproducible results | step 9 (config id changes), step 10 (export with config, lineage and label), sandbox tests | COMPLETE AND VERIFIED |
| Copilot questions (9) | all 9 answered from tools (parametrised test) + browser step 11 | COMPLETE AND VERIFIED (deterministic mode) |
| Local language-model wording | unchanged from 6B: loopback-only, validated, Ollama not installed | IMPLEMENTED BUT NOT VALIDATED |
