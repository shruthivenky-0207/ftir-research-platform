# Phase 4B / 4E: Preprocessing Variants and Performance (MEASURED, local)

**Engineering comparison only.** There's no validated polymer reference library yet, so nothing here measures identification accuracy. Evidence: `reports/phase4_benchmark.json`, `reports/phase4_figures/overlays_by_stratum.png`.

## Level 2: variant comparison (2,160 real Silver spectra, stratified, seed 20261110)

QC outcome, identical for every variant: 1,591 ELIGIBLE, 568 WARNING, 1 INVALID.

| Variant | config_id | spectra/s | matched peaks (median) | lost / spectrum | new / spectrum | rel. prominence Δ (median) | residual quiet level (AU) | points < −0.02 | quiet noise | failed | non-finite out |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A control | `40ec66b9ce50a675` | 55,061 | 1.00 | 0.00 | 0.00 | 0.000 | 0.672 | 6.97% | 6.5e-4 | 0 | 0 |
| B AsLS (λ=1e6, p=0.001) | `2329d821642dcc06` | 2,125 | 0.99 | 1.50 | 7.36 | 0.011 | **0.029** | 0.15% | 6.5e-4 | 0 | 0 |
| B rubber-band | `aa70304ae99a9e2c` | 828 | 1.00 | **0.71** | 8.55 | **0.006** | 0.072 | 0.00% | 6.5e-4 | 0 | 0 |
| C AsLS + L2 | `425dbee2f7294d6f` | 1,979 | 0.99 | 1.50 | 7.36 | 0.011 | n/a | n/a | (scaled) | 0 | 0 |
| C AsLS + SNV | `843c8828ed4ea19b` | 2,037 | 0.99 | 1.50 | 7.36 | 0.011 | n/a | n/a | (scaled) | 0 | 0 |
| D AsLS + SG(7,2) + L2 | `858162b1fd390db9` | 2,014 | **0.84** | **10.49** | 3.45 | 0.017 | n/a | n/a | (scaled) | 0 | 0 |

"New" peaks appear mainly because baseline removal shrinks peak-to-peak, which lowers the relative detection threshold. They aren't fabricated signal; a test checks that no corrected value exceeds the original range.

**Per stratum (lost peaks per spectrum):**

| Variant | clean | high_ab | negative_ab | nonfinite-tile | random |
|---|---:|---:|---:|---:|---:|
| AsLS | 1.89 | 0.51 | 2.69 | 0.64 | 1.35 |
| Rubber-band | 0.57 | 0.28 | 1.58 | 0.40 | 0.57 |
| SG smoothing (D) | 6.99 | 16.24 | 9.97 | 10.54 | 8.73 |

## Findings

1. **Smoothing (D) is rejected as a default.** A Savitzky–Golay window of 7 points (22 cm⁻¹) is about 2.8× the 8 cm⁻¹ instrument resolution, so it loses about 10.5 peaks per spectrum and matching drops to 84%. Smoothing is **off** (`SmoothingConfig.method="none"`). Valid windows are restricted to 5 points up to n/20, and an even window raises an error.
2. **AsLS vs rubber-band is a trade-off, not a winner:**
   - **AsLS flattens the baseline better** (residual 0.029 vs 0.072 AU). But it bows under the broad 3400 cm⁻¹ O–H band, removing part of it, and leaves a step at the 1200–1250 cm⁻¹ substrate edge (see the overlays).
   - **Rubber-band preserves broad bands and peaks best** (lost 0.71 vs 1.50 per spectrum) and never goes below zero. But it leaves more residual curvature and is 2.6× slower.
3. **Normalization:**
   - **L2 vs SNV:** identical peak metrics (both are scale-invariant). L2 keeps every value ≥ 0 after baseline removal, while SNV centres at 0.
   - **Near-empty pixels:** both amplify noise on background pixels (max AB around 0.02), as the overlay shows. That points to particle/background segmentation (Phase 5) or a minimum-signal rule, which is a **researcher decision**.
   - **Safety:** zero-norm and constant inputs return NaN plus `NORMALIZATION_UNSAFE`, never inf.
4. **Grid:** there's a single native grid, so **no interpolation** is applied. `harmonize()` exists and refuses to extrapolate.

**Provisional engineering default:** `C_asls_l2`, i.e. AsLS (λ=1e6, p=0.001, 10 iterations), no smoothing, L2. **This is not a scientific selection.** Rubber-band + L2 is the main alternative, and the choice depends on whether the broad O–H band should be kept. Both run in the same pipeline under different `config_id`s and coexist without overwriting each other.

## Level 3: bounded benchmark (36,864 real spectra, `C_asls_l2`, real Gold Delta writes)

| Measure | Value (measured) |
|---|---|
| Wall time | 20.8 s for 36,864 spectra, **1,775 spectra/s** (one process, Apple Silicon, 10 cores available) |
| Stage time | baseline 17.29 s (83%) · QC 0.48 s · normalization 0.15 s · smoothing 0 |
| Peak memory (RSS) | 2.63 GB for 4,096-spectrum chunks (input plus float64 working copies) |
| Outcome | 36,800 processed (27,110 ELIGIBLE + 9,690 WARNING), 21 EXCLUDED, 43 INVALID, 0 FAILED |
| Gold rows | 73,728 = 36,864 QC + 36,800 spectra + 64 exceptions |
| Delta size | `gold_preprocessed_spectra` 132 MB (**~3.6 KB per spectrum**, float32 arrays are nearly incompressible), 9 files; `gold_spectrum_qc` 4.5 MB (~122 B per spectrum) |
| Execution model | Vectorized numpy for QC and normalization. AsLS is a per-spectrum banded solve (5-diagonal, n=882), so throughput is bound by the solver loop. Distribution over many processes or Spark tasks is warranted only for the full 3M backfill; see `phase4_cost_assessment.md`. |
