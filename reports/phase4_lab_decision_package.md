# Phase 4 Laboratory Decision Package

**Purpose:** to get seven laboratory decisions needed before the production Gold run and Phase 5 polymer identification.
**Status of every item: PENDING LAB.** The recommendations below are *engineering recommendations*, not laboratory approvals.

**Sources:**
- Questions: `reports/phase4_scientific_validation.md` §D, quoted verbatim.
- Measurements: `phase4_silver_profile.md` / `.json` (all 3,056,640 Silver spectra), `phase4_preprocessing_benchmark.md` (2,160-spectrum stratified subset), `phase4_gold_validation.json` (36,864-spectrum pilot).
- Figure: `phase4_figures/overlays_by_stratum.png`.

**Mapping to the requested topics:**
- In the source report, **baseline method** is part of Q1, and the **1200–1250 cm⁻¹ edge** is part of Q2.
- Q4 (**dead pixels**) is an additional question in the source report.
- All seven source questions are kept unchanged below.

## Summary table

| # | Question (short) | Key evidence | Engineering recommendation | Owner | Scientific impact | Blocks |
|---|---|---|---|---|---|---|
| 1 | Water/matrix; suppress or preserve (AsLS vs rubber-band)? | 89% of high-AB spectra peak at 3100–3700 cm⁻¹, with a ~1640 cm⁻¹ companion | Rubber-band as the default **if** the band is matrix the lab wants preserved for review; AsLS if it should be suppressed. **Unresolved.** | PI + lab | Baseline choice changes which bands reach matching | Gold full run; Phase 5 matching config |
| 2 | Filter material; exclude 1199–1250 cm⁻¹? | Steep rise below ~1250; median min AB 0.63 | Keep the data; **mask 1199–1250 in matching only**, pending confirmation | Lab (sample prep) | Removes an edge artefact, but may remove real bands near 1240 (e.g. PET C–O ~1241) | Phase 5 matching mask |
| 3 | High-absorbance threshold for the LUMOS-II FPA? | 6.57% > 2.5 AU; 29.1% > 2.0; 0.25% > 3.0 | Keep 2.5 AU as a **provisional warning flag** (no exclusion) | Instrument specialist | Changes which spectra are warned or excluded | Gold QC defaults |
| 4 | Dead-pixel fill AB = 6.0? | 201 spectra, constant AB 6.0, NaN sample channel, identical to Silver `NONFINITE_VALUES` | Treat as INVALID (already done) | Instrument specialist | None if confirmed | Nothing (already safe) |
| 5 | How to identify background pixels? | Near-empty pixels (max AB ~0.02) amplify noise after L2 | Add a provisional low-signal flag; prefer lab-approved masks | PI + lab | Prevents background being "identified" as a material | Phase 5 eligibility |
| 6 | Water-vapour reference available? | Ratio rules flagged 53% (1450–1750) and 95% (3700–3900) of spectra; disabled | Request a reference; no correction until supplied | Lab | Without it, vapour lines stay in spectra | Optional correction stage |
| 7 | Which polymer reference spectra? | None present in the project | Request a lab-approved, same-instrument library | PI | **Real identification impossible without it** | All real Phase 5 identification |

## Detail

### Q1: Water / matrix
**Original:** "the dominant high-absorbance feature is a broad 3100–3700 cm⁻¹ band with a ~1640 cm⁻¹ companion. Is this water (wet sample or filter) or a hydrated substrate? Should it be suppressed (AsLS-like) or preserved (rubber-band)?"

**Evidence:**
- Of 200,925 spectra above 2.5 AU, 178,798 (89%) have their maximum at 3100–3700 cm⁻¹, and the median number of points above 2.5 is only 2 of 882.
- Only 16.3% show a noisy detector-floor signature.
- The overlays show a broad 3400 band plus a ~1640 band, a pattern consistent with liquid water. This is an observation, not a conclusion.

**Options:**
- **(a) AsLS (λ=1e6, p=0.001):** flattest baseline (residual 0.029 AU), but it removes part of the broad band and leaves a step at 1200–1250.
- **(b) Rubber-band:** keeps broad bands (lost peaks 0.71 vs 1.50 per spectrum, rel. prominence change 0.006 vs 0.011), but leaves more curvature (0.072 AU) and is 2.6× slower.
- **(c) No correction:** this is the control.

**Risks:**
- (a) can distort real broad polymer bands, for example polyamide or polyurethane N–H/O–H.
- (b) leaves water in spectra that will be matched.

**Gold impact:** selects the `config_id` for the production run.
**Phase 5 impact:** a water band strongly shapes correlation scores, so the decision also determines whether 3100–3700 cm⁻¹ is masked during matching.
**Can implementation proceed?** Yes. Both methods are implemented, and a config switch doesn't need any code change.

### Q2: Substrate / filter
**Original:** "which filter material was used (for example, alumina/Anodisc)? The steep rise below ~1250 cm⁻¹ and the elevated absorbance floor (median minimum AB 0.63) suggest a strongly absorbing substrate. Should 1199–1250 cm⁻¹ be excluded from matching?"

**Evidence:**
- 4,951 high-AB spectra have their maximum at 1200–1300 cm⁻¹.
- The median minimum AB is 0.631 (p95 1.012).
- AsLS leaves an artificial step at the edge, while rubber-band follows it.

**Options:**
- **(a) Keep the region:** may match substrate rather than particle.
- **(b) Mask it in matching only:** Silver and Gold stay intact.
- **(c) Exclude it from Gold:** not recommended, because it's destructive in intent.

**Risk:** the 1199–1250 range overlaps documented polymer bands near 1240–1250 (PET, PVC). This is literature knowledge to be confirmed against the lab's reference library.

**Phase 5 impact:** this is a configurable `mask_ranges` parameter in the matching engine.

### Q3: High-absorbance threshold
**Original:** "2.5 AU flags 6.6% of spectra; 2.0 would flag 29.1% and 3.0 only 0.25%. What's the defensible limit for this LUMOS-II FPA?"

**Evidence:**
- Threshold sensitivity on all spectra: 1.5 → 66.3%, 2.0 → 29.1%, 2.5 → 6.57%, 3.0 → 0.25%, 3.5 → 0.011%.
- By sample at 2.5: 261008 1.53%, 261009 7.52%.

**Recommendation:** 2.5 AU stays a *warning* (spectra are still processed). Only broadband opaque pixels (≥50% of points above the threshold, 137 spectra) are excluded.

**Impact:** decides WARNING vs EXCLUDED counts in Gold, and the Phase 5 eligibility gate.

### Q4: Dead pixels
**Original:** "201 pixels have AB = 6.0 with a NaN sample channel. Please confirm this is the instrument's dead-pixel fill."

**Evidence:** the 201 flat spectra are exactly the same set as Silver's 201 `NONFINITE_VALUES` spectra.

**Status:** already INVALID in Gold. Confirmation only formalizes the rule. There's no Phase 5 impact (they're never matched).

### Q5: Background pixels
**Original:** "how should empty background pixels be identified (minimum signal, segmentation masks from the `embeds` / brightfield data) before normalization?"

**Evidence:**
- An example pixel with max AB ~0.02 shows noise amplified by L2 normalization (overlay "negative_ab").
- `*embeds.hdf5` (ML outputs with `annot_ids`) and `BF_refl` / `fluo_refl_HDR` image mosaics exist in Bronze but aren't in Silver.

**Options:**
- **(a) Minimum-signal threshold:** simple, but needs a lab-chosen value.
- **(b) Lab segmentation masks:** best, but need provenance and alignment to FPA tiles.
- **(c) Both.**

**Phase 5 impact:** background pixels must be `UNCLASSIFIABLE`, never matched to a material.

### Q6: Water vapour
**Original:** "is a reference water-vapour spectrum available for this instrument, to enable a valid vapour flag and correction?"

**Evidence:** two ratio rules failed (53% and 95% flagged). The flag is disabled, and the metric is recorded only.

**Impact:** without a reference, vapour lines remain in spectra. Phase 5 can mask vapour-dominated regions if the lab specifies them.

### Q7: Reference library
**Original:** "which polymer reference spectra (same instrument and mode) can validate preprocessing for identification in Phase 5?"

**Evidence:** no reference spectra exist in the project.

**Request:**
- **What to send:** the source, the files, the measurement mode (transmission FPA preferred), instrument compatibility, polymer and non-plastic coverage, license and provenance.
- **Ground truth:** any independently characterized particles, for validation.

**Impact:** **this is the blocker for every real identification.**
