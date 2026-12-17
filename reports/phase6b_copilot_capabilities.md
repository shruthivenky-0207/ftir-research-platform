# FTIR Research Copilot: Capabilities

## Mode actually in use

- **Deterministic research assistant (verified tools, no language model).** Ollama is **not installed** on this Mac (checked 2026-11-10; Apple M5, 16 GB RAM), so every answer is built from computed tool evidence using fixed templates. The interface labels this mode on every answer and never calls it generative AI.
- **Optional local language model.** `copilot/local_llm.py` talks only to `http://127.0.0.1:11434`; any other host is rejected.
  - It uses an already-installed model of 6 GB or less (preferring small 2–8B models) and never downloads one.
  - The model only rewords the evidence. If its wording contains a number not in the evidence, a polymer name, a confidence or probability claim, a particle count, or code, `response_validator` rejects it and the deterministic answer is shown instead.
  - This path is tested with a fake model (`test_model_wording_with_fabrication_is_rejected`) but has **not** been run against a real model (status: implemented, not validated).

## Pipeline

question → active context (sample, tile, pixel, window, QC thresholds, processing, comparison) → `intent_router.route` (deterministic, reads the question only) → allowlisted tools → `Evidence` (answer, scope, calculation, units, method, sources, caveats, table, citations, navigation actions) → validator → optional local wording → response with provenance.

## Allowlisted tools (`copilot/tool_registry.py`, 19)

`get_sample_metadata`, `explain_sample_id`, `list_sample_tiles`, `get_tile_metadata`, `get_spectrum` (pixel or mean), `compare_spectra`, `calculate_metric`, `explain_metric`, `get_qc_summary`, `rank_tiles`, `get_qc_flags`, `get_processing_history`, `compare_preprocessing`, `get_data_provenance`, `find_related_samples`, `search_local_reports`, `get_scientific_limitations`, `describe_export`, `unusual`.

Each tool has typed parameters with choices and ranges, and a strict tile-id format. Tools have no path, SQL or code arguments. Any failure becomes a `needs_context` or `error` evidence card rather than a guess.

## The 20 required questions

All 20 are answered from tools; each is a parametrised test in `tests/dashboard/test_copilot_tools.py`.

| Question | Tool(s) | Evidence |
|---|---|---|
| What is this sample? | get_sample_metadata | registry facts with trust level |
| What do the numbers in this sample mean? | explain_sample_id | id / field code / replicate; clue vs verified |
| How many spectra are available? | calculate_metric ×3 | tile 1,024 · slice 36,864 · full 3,056,640 (separate scopes) |
| How many spectra failed quality checks? | get_qc_summary | (INVALID + EXCLUDED) / inspected, with substitution |
| Why was this pixel flagged? | get_qc_flags | every rule: measured value vs threshold |
| What is the absorbance range? | calculate_metric (max, mean), get_spectrum | tile and pixel |
| What is the average spectrum? | get_spectrum(mean) | peak value and position, sampled table |
| Which tile has the most QC warnings? | rank_tiles | all 2,985 tiles, documented ranking and tie-break |
| Compare these two spectra. | compare_spectra | cosine similarity (not identification), largest difference |
| What changed after baseline correction? | compare_preprocessing | background removed, peak preservation |
| Why does this spectrum look unusual? | unusual | within-tile percentiles + QC rules |
| Which samples have incomplete data? | find_related_samples | decoded / expected OPUS files |
| Where did this spectrum come from? | get_data_provenance | Drive id → S3 key and version → spectrum_id |
| What does this calculated percentage mean? | explain_metric | seven-part explanation with substitution |
| Which preprocessing configuration produced this result? | get_processing_history | C_asls_l2, config id, this pixel's stored row |
| Can this sample be used for polymer identification? | get_scientific_limitations(polymer) | library empty; what is needed |
| Why is sample 261005 restricted? | limitations + metadata | no OPUS originals |
| What are the limitations of these data? | limitations(general) | six limitations |
| What should the lab verify next? | limitations(next_steps) | seven decisions parsed from the decision package, cited |
| How do I export this comparison? | describe_export | local CSV / JSON |

## Declined questions

Polymer identity, particle counts or size, contamination, concentration or abundance, and confidence or probability are each declined with the specific missing evidence. For contamination, the observed QC measurements of the selected tile are listed instead.

## Safety measures (tested)

- **Prompt injection.** Routing reads only the user's question. Metadata, file names and retrieved text are rendered inert by `safe_text` (no HTML, links or code; identifiers kept exact) and are quoted as data. The model prompt marks the evidence as untrusted.
- **Tools.** No arbitrary code, shell, SQL or file paths; unknown tools and arguments are rejected.
- **Network.** No cloud calls; the network-blocking fixture asserts zero non-loopback connections.
- **Read-only data.** Raw arrays are write-protected, and the pilot file's SHA-256 is unchanged after a full copilot session.

## Measured performance (this Mac)

- Registry plus cached per-tile QC load: 1.45 s. Building that cache the first time takes about 6 s and happens once per QC configuration.
- Copilot, 20 questions: median 1 ms, maximum 399 ms (`unusual` computes 1,024 similarities).
- Process peak RSS during the measurement: about 1.2 GB.

## Limitations

- The intent router is pattern-based. Unusual phrasings fall back to report search, which returns cited passages rather than a computed answer.
- Document search is keyword (BM25), not semantic.
- Answers about an uploaded file use its in-memory spectra only; the upload has no project lineage.
