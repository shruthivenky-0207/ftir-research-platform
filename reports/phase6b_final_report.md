# Phase 6B Final Report: FTIR Research Intelligence (local)

**Date:** 2026-11-10.
**Cloud activity:** no AWS, Databricks or AI-service calls. The Databricks App stayed stopped and no models were downloaded.
**Run:** `.venv/bin/streamlit run dashboard/app.py`, then open http://localhost:8501.

## Status summary

### COMPLETE AND VERIFIED (automated tests and browser)

- **Sample Registry** (`intelligence/sample_registry.py`)
  - Identity comes from instrument metadata (OPUS sample name, instrument, detector, date, operator, method), the Drive manifest and Silver lineage.
  - Folder-name parts are labelled *filename clue (unverified)*. Unknowns are labelled *not recorded*.
  - Identifiers are preserved exactly, including "Owytee".
  - Includes search, ambiguity handling and temporary upload records.
- **Metric Registry** (`intelligence/metric_registry.py`)
  - 14 metrics, each with formula, units, numerator and denominator, null rule, assumptions, limitations, status and version.
  - The seven-part "Explain calculation" uses real substitution, e.g. `(84 / 1,024) × 100 = 8.203125%`.
  - Eight explicit scopes, never mixed.
- **Full-dataset per-tile QC from local metrics** (`intelligence/calculation_engine.py`)
  - Reproduces the published totals exactly (2,820,041 / 236,261 / 137 / 201).
  - Lets the app answer "which tile has the most warnings" across all 2,985 tiles: **RN0706-5_Rep1_reg4_0.0, 972 of 1,024 spectra = 94.921875%** (default thresholds).
- **FTIR Research Copilot** (`copilot/`)
  - 19 allowlisted tools; all 20 required questions answered and tested.
  - Polymer, particle, contamination, concentration and confidence questions are declined with reasons.
  - Evidence cards show scope, calculation, sources, caveats, tables, citations, and navigation actions ("Open this pixel").
  - Document search cites file, heading and line range.
- **Linked interactions** (`components/linked_selection.py`, `filters.py`)
  - Persistent sidebar for sample, region, tile, channel and pixel; click-to-select on the map.
  - Shared comparison workspace across tiles.
  - Quality sliders feed the copilot's thresholds; copilot and search actions navigate the app.
  - The active-context bar appears on every page.
- **Pages**
  - New: Research overview, Sample intelligence, Research copilot.
  - Upgraded: Spectral laboratory (selected pixel and comparison, difference spectrum, peak markers, similarity card, documented CSV export), Spatial explorer (click selection, QC-status map), Quality intelligence (explainable KPIs, full-dataset tile ranking, drill-down to an exact pixel), Preprocessing laboratory (approval status, config id, peak-preservation card, context-linked pixel), Data provenance (lineage of the selected spectrum), Sample import (temporary registry entry, copilot-aware).
  - Glossary kept.
- **Exports**
  - Comparison CSV whose header gives scope, sample, tile SHA-256, spectrum ids, processing state and registry version.
  - Research summary JSON with context, conversation, evidence and the metric definitions used.

### IMPLEMENTED BUT NOT VALIDATED

- Optional local-LLM wording through Ollama. Ollama is not installed. The adapter is loopback-only and the validator rejects fabricated wording; tested with a fake model only.

### PARTIALLY IMPLEMENTED

- Explain actions on older plain cards (tile summary, map min/max, upload counts).
- Tile-versus-tile comparison works through the comparison workspace, but there is no side-by-side map view.

### BLOCKED

- Polymer identification: no approved reference library (Q7).
- Physical particle size or count: pixel pitch unverified, no segmentation.
- Sample 261005: no OPUS originals.

### DEFERRED

- Problematic-spectral-regions chart.
- Semantic search.
- Updating the stopped Databricks App copy.

## Tests and validation

| Gate | Result |
|---|---|
| Lint and format | ruff check and ruff format --check pass |
| Offline suite | 206 passed, 7 deselected (cloud) |
| Dashboard suite | 131 passed (40 existing + 2 page params + 89 new) |
| Browser (Playwright) | 15/15 checks; 0 external requests; 0 console errors |

The browser run found and fixed two real defects:

- The context bar lagged by one interaction.
- An uploaded file wasn't offered in the sidebar until a second interaction.

## Data scope and provenance

- **Local 36-tile slice** (36,864 spectra): stratified on purpose and shown with a purple "not representative" badge.
- **Full Silver:** historical Phase 4 metrics (3,056,640 spectra), blue badge.
- **Trial Gold:** C_asls_l2 (config 425dbee2f7294d6f), labelled experimental.
- **Derived cache:** written only to `data/derived/dashboard/` and keyed by QC configuration hash.
- **Raw files:** unchanged (SHA-256 asserted in tests).

## Local model availability

- Hardware: Apple M5, 16 GB RAM.
- Ollama: not installed. No model weights downloaded. The copilot runs fully in deterministic mode.
- To enable wording later (needs your approval): install Ollama and pull a ≤ 3–4B model, e.g. `llama3.2:3b`, about 2 GB. The app detects it automatically and still validates every number.

## Measured performance

| Measurement | Result |
|---|---|
| First page render (browser) | 4.7–6.5 s |
| Page switches (AppTest) | 0.1–2.5 s |
| Copilot answer | median 1 ms, max 399 ms |
| Per-tile QC cache build (first run) | about 6 s |
| Peak memory | about 1.2 GB |

## Files

### New

- `dashboard/intelligence/`: `sample_registry.py`, `metric_registry.py`, `calculation_engine.py`, `scientific_context.py`, `evidence_builder.py`, `report_search.py`
- `dashboard/copilot/`: `assistant.py`, `tool_registry.py`, `intent_router.py`, `local_llm.py`, `response_validator.py`, `prompts.py`
- `dashboard/components/`: `linked_selection.py`, `explainable_metric.py`, `sample_identity.py`, `evidence_panel.py`, `research_copilot.py`
- `dashboard/views/`: `research_overview.py`, `sample_intelligence.py`, `copilot_page.py`
- `scripts/phase6b_browser_validation.py`
- `tests/dashboard/`: `test_sample_registry.py`, `test_metric_registry.py`, `test_calculation_engine.py`, `test_copilot_tools.py`, `test_copilot_safety.py`, `test_context_sync.py`, `test_scientific_integrity.py`

Module layout note: the deterministic fallback lives in `assistant.py` plus `intent_router.py`, rather than a separate `deterministic_fallback.py`, to avoid an empty module.

### Modified

- `dashboard/app.py`
- `dashboard/components/`: `filters.py`, `theme.py`, `charts.py` (clickable heatmap)
- `dashboard/views/`: `spectral_explorer.py`, `spatial_explorer.py`, `quality_control.py`, `preprocessing_comparison.py`, `data_provenance.py`, `sample_upload.py`, `sample_overview.py`
- `tests/dashboard/test_no_cloud_calls.py`

### Reports

- `phase6b_data_dictionary.md`, `phase6b_metric_definitions.md`, `phase6b_copilot_capabilities.md`, `phase6b_dashboard_acceptance.md`, `phase6b_browser_validation.md` (+ `.json`), `phase6b_pytest_output.txt`
- Screenshots: `reports/phase6b_screenshots/`

## Demonstration (no internet, no Databricks)

1. Open **Research overview**. Blue full-dataset figures versus purple slice figures; press *Explain calculation* on "Usable-with-caution rate".
2. Open **Sample intelligence** and search `RN0706-5`.
   - Read the identity table: ✔ instrument facts versus ? folder clues versus – not recorded.
   - Ask "What do the numbers in sample 261008 mean?"
3. Search `reg4_7` and click **Open tile**.
4. Open **Spatial explorer**, choose "Quality status with the active rules" and **click a bright pixel**. The sidebar, spectrum and context bar all follow.
5. In the copilot panel, ask "Why was this pixel flagged?". Open *Evidence* to see each rule's measured value against its threshold.
6. Click *Add pixel to comparison*, click a dark pixel, then ask "Compare these two spectra."
7. Open **Spectral laboratory** and choose "Difference spectrum"; turn on peak markers.
8. Open **Preprocessing laboratory**: switch between AsLS and rubber band, then ask "What changed after baseline correction?"
9. Ask "What conclusions can these data support?" and then "What should the lab verify next?" (seven decisions, cited).
10. Ask "What polymer is this?" to show the evidence-based refusal.
11. On the **Research copilot** page, use *Download research summary*. On Spectral laboratory, use *Download comparison*.

**If no language model is running:** this is already the default path. Everything above runs in deterministic mode.

## Scientific limitations (unchanged)

- Thresholds and preprocessing are engineering defaults pending seven lab decisions.
- There is no reference library.
- Pixels are not particles, and physical scale is unverified.
- Sample type, location and collection date are not recorded locally.
- Sample 261005 is excluded.
- The local slice is non-representative.

## Outstanding work

- Lab answers to Q1–Q7.
- The sample-naming convention, so filename clues can become verified metadata.
- Original OPUS files for sample 261005.
- Optional: approval to install a small local model.
- Optional: extend Explain actions to the remaining plain cards.
- Optional: refresh the Databricks App bundle (stopped; not touched).

Improvement is measured, not asserted:

- 20/20 required question types are answered from tools, against 0 before.
- 14 metrics have traceable formulas.
- 15/15 browser interactions pass.
- 89 new tests.
