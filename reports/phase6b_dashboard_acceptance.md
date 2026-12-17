# Phase 6B Dashboard Acceptance

Test commands and results (2026-11-10):

- `.venv/bin/ruff check . && .venv/bin/ruff format --check .`: all checks passed.
- `.venv/bin/pytest -q -m "not cloud"`: **206 passed**, 7 deselected (cloud). Output: `reports/phase6b_pytest_output.txt`.
- `tests/dashboard`: **131 passed**. That is 40 existing tests, 2 added by extending the page test to 10 pages, and 89 new:
  - registry 11, metrics 12, engine 6, copilot tools 30, copilot safety 17, context sync 6, integrity 7.
- Browser: **15/15** (`reports/phase6b_browser_validation.md`).

The existing page test previously passed even with stale page names, because Streamlit silently ignored them. It now asserts that the requested page actually rendered.

| Acceptance criterion | Evidence | Status |
|---|---|---|
| Existing dashboard remains functional | 40 original tests pass; all 10 pages render in AppTest and in the browser with 0 exceptions and 0 console errors | COMPLETE AND VERIFIED |
| Sample identities consistent across pages | one `SampleRegistry` feeds the sidebar labels, Sample intelligence, overview inventory and copilot | COMPLETE AND VERIFIED |
| All displayed metrics have explainable calculations | new KPI cards (overview, sample, quality, preprocessing, spectral similarity) use the registry and "Explain calculation" popovers; browser check 7 | COMPLETE AND VERIFIED for new cards; see deferred item 1 |
| Working local research copilot | 20/20 required questions tested; browser checks 9–11 | COMPLETE AND VERIFIED (deterministic mode) |
| Sample, tile and pixel context synchronised | sidebar → context → copilot; map click → pixel; copilot or search "Open tile" → sidebar and page; QC sliders → copilot thresholds (browser checks 4–8, `test_context_sync.py`) | COMPLETE AND VERIFIED |
| Scientific unknowns remain unknown | `Fact` status "not recorded"; completeness "not defined" for 261005; tests in registry and integrity files | COMPLETE AND VERIFIED |
| No cloud billing from inference | no LLM installed; adapter is loopback-only; network-blocking tests | COMPLETE AND VERIFIED |
| No unapproved polymer identification | guard and validator tests; production library empty | COMPLETE AND VERIFIED |
| Real-data demo runnable | browser run uses real tiles and a real OPUS upload | COMPLETE AND VERIFIED |
| Local language-model wording | adapter and validator implemented; tested with a fake model only | IMPLEMENTED BUT NOT VALIDATED (Ollama not installed) |

## Deferred or partial items

1. **Older cards are not yet in the registry.** Plain cards on the pre-existing tile summary ("Selected tile at a glance"), the spatial map min/max and the upload page counts still have no Explain action. Their numbers are direct reads, not rates. *(PARTIALLY IMPLEMENTED)*
2. **Signal-to-noise and baseline drift** are in the registry and copilot, but labelled experimental: there is no lab-approved noise window. *(IMPLEMENTED, flagged experimental)*
3. **Tile-to-tile comparison** is supported through the comparison workspace (pixels from any local tile). There is no side-by-side two-map view. *(PARTIALLY IMPLEMENTED)*
4. **"Problematic spectral regions" chart** on the Quality page is not built. The strongest-absorbance wavenumber is reported per pixel by `get_qc_flags`. *(DEFERRED)*
5. **Semantic document search** needs a local embedding model, and none is installed. *(DEFERRED)*
6. **The Databricks App copy** still holds the Phase 6A version. It is not updated and is stopped. *(DEFERRED by scope)*
