# Phase 5 Acceptance Results

Evidence: `reports/phase5_pytest_output.txt` (25 passed, exit 0), `reports/phase5_full_offline_pytest_output.txt` (75 passed, 7 deselected, exit 0), `reports/phase5_pilot_output.txt`. All references in the tests are **synthetic fixtures** (`FIXTURE_*`, Gaussian bands), so the results show software correctness only.

| # | Required test | Expected | Actual | Status | Test |
|---|---|---|---|---|---|
| 1 | Valid reference accepted | library builds, manifest + checksum | as expected | PASS | `test_01` |
| 2 | Missing label rejected | `MISSING_LABEL` | as expected | PASS | `test_02` |
| 3 | Non-finite reference rejected | `NONFINITE_VALUES` | as expected (+ empty, dimensions, duplicate axis, source, mode) | PASS | `test_03`, `test_03b` |
| 4 | Incompatible grid detected | `INSUFFICIENT_OVERLAP`, `INCOMPATIBLE_MODE` | as expected | PASS | `test_04` |
| 5 | Pearson correct | +1 / −1 on known vectors | as expected | PASS | `test_05_06_07` |
| 6 | Cosine correct | 1.0 and 20/30 | as expected | PASS | `test_05_06_07` |
| 7 | Spectral angle correct | 0 and arccos(20/30) rad | as expected | PASS | `test_05_06_07` |
| 8 | Constant spectrum handled | UNCLASSIFIABLE_QUALITY | as expected | PASS | `test_08` |
| 9 | Zero-norm handled | NaN scores, UNCLASSIFIABLE_QUALITY | as expected | PASS | `test_09` |
| 10 | Identical spectrum ranks first | rank 1 = itself for all 3 methods | as expected | PASS | `test_10` |
| 11 | Deterministic ranking | ties broken by ref_id; SAM ascending | as expected | PASS | `test_11` |
| 12 | Top-K count | K, or fewer when there are fewer refs | 2 / 4 | PASS | `test_12` |
| 13 | Missing reference collection | UNKNOWN `NO_VALID_REFERENCES`; production catalog empty | as expected | PASS | `test_13` |
| 14 | Low-quality not classified | INVALID / EXCLUDED / non-finite give UNCLASSIFIABLE_QUALITY | as expected | PASS | `test_14` |
| 15 | Unknown logic | below threshold and no-threshold give UNKNOWN; unapproved library can't produce a candidate | as expected | PASS | `test_15`, `test_15b` |
| 16 | Ambiguous logic | blended spectrum gives AMBIGUOUS; best-per-material aggregation without count bias | as expected | PASS | `test_16`, `test_16b` |
| 17 | No probability claim | no probability or confidence fields or %; `validated=False` | as expected | PASS | `test_17` |
| 18 | Versions recorded | config_id, library version, ident_version on every record | as expected | PASS | `test_18` |
| 19 | Inputs unchanged | query and reference arrays identical after run | as expected (+ mask applied) | PASS | `test_19`, `test_19b` |
| 20 | No unauthorized cloud writes | no network during identify; no cloud SDK use in module | as expected | PASS | `test_20` |

**Additional:** processing failure is a first-class outcome (`test_processing_failure_is_first_class`), config validation (`test_config_validation`), and the import has no side effects. **20/20 required: PASS. 25/25 total.**

**Not tested / not claimed:** real polymer identification accuracy (no approved library or ground truth); calibration and grouped-split leakage (no labels; not implemented); Delta writes for identification tables (not created); derivative matching (not implemented).
