# Draft email (NOT SENT; to be sent or forwarded by Shruthi)

**From:** shruthi._.venky@tamu.edu
**To:** shruthi._.venky@tamu.edu (to forward to the professor and lab)
**Subject:** FTIR microplastics pipeline: 7 decisions needed before full processing

Dear Professor and team,

The data platform for the Riverbed FTIR dataset is now built and tested:
- All 21,265 original files are safely stored in AWS.
- 2,985 instrument files have been parsed into 3,056,640 pixel spectra.
- The preprocessing step (baseline correction, quality checks) works and has been tested on a 36,864-spectrum sample.

Before we run it on the full dataset and start matching spectra to polymers, we need a few scientific decisions from you. Short answers are fine; I've suggested a default for each.

1. **Water / matrix.** Most high-absorbance pixels show a broad band at 3100–3700 cm⁻¹ with a second band near 1640 cm⁻¹, which looks like water. Were the samples or filters wet, or is the substrate hydrated? Should this band be removed by baseline correction or kept? *Suggested default: keep it (rubber-band method) and mask it during matching.*
2. **Filter material.** Which filter was used (for example alumina/Anodisc)? Spectra rise steeply below ~1250 cm⁻¹. May we ignore 1199–1250 cm⁻¹ when matching? The data itself is kept. *Suggested default: yes, mask it.*
3. **High-absorbance limit.** 6.6% of spectra exceed 2.5 absorbance units (29% exceed 2.0, 0.25% exceed 3.0). What limit is reliable for the LUMOS-II FPA? *Suggested default: 2.5 as a warning only.*
4. **Dead pixels.** 201 pixels have a constant absorbance of 6.0 and missing sample data. Is this the instrument's dead-pixel marker? *Suggested default: yes, exclude them.*
5. **Background pixels.** How should we recognise empty background pixels: a minimum-signal rule, or your segmentation/brightfield masks? Who can provide the masks?
6. **Water-vapour reference.** Do you have a water-vapour reference spectrum for this instrument?
7. **Polymer reference library (most important).** Which reference spectra should we use for identification? Ideally they're measured on the same instrument in transmission mode. Please also send their source and license, the list of polymers and non-plastic materials covered, and any particles whose identity is already known (for validation).

Separately, sample **261005_RN0706-4_Snake_after_Boise_Owytee_Rep2** is missing its original OPUS `.0` files; I'll send a separate note with the details.

Replying inline with "1: …, 2: …" is perfect. Thank you!

Best regards,
Shruthi Venkataraman
shruthi._.venky@tamu.edu
