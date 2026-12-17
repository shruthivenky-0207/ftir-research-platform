# Demo Guide: FTIR Lab Explorer (tomorrow)

## Before the meeting (2 minutes)
```bash
cd ~/lab-work
.venv/bin/streamlit run dashboard/app.py      # opens http://localhost:8501
```
- **No internet, AWS login or Databricks session is needed.**
- **Fallback:** if the browser doesn't open automatically, go to http://localhost:8501.
- **Health check:** `curl localhost:8501/_stcore/health` should print `ok`.

## Suggested 10-minute sequence

The dashboard now uses plain language throughout, with a **📖 Glossary of terms** page you can open if anyone asks what a term means.
1. **📋 Sample overview.** The sidebar defaults to sample 261008, region reg1. Point out the green badge "Verified real laboratory data · raw instrument measurement", the 3996–1200 cm⁻¹ range with 882 points, and the pilot coverage note (36,864 of 3,056,640 spectra, stratified).
2. **📈 Spectrum explorer.** Change the pixels in the multiselect and turn on "Add the average of all pixels", then try each option under "How to draw them" (stacked, typical spectrum with spread, density map). Zoom into 3100–2800 cm⁻¹. Open "Compare with the cleaned version from the trial processing run", which is clearly labelled not lab-approved.
3. **🗺️ Pixel map explorer.** "Colour each pixel by: Value at one wavenumber" at 2915 cm⁻¹, then switch "Map style" to "3-D landscape" and drag to rotate. Change the row and column to show a pixel's spectrum and the 3-D waterfall of its row. Say clearly: *measurement map, not particle segmentation*.
4. **Compare two measured spectra.** Back in Spectrum explorer, pick two pixels: one bright on the map, one dark.
5. **🩺 Quality check.**
   - **Section A** has the whole-dataset numbers (measured). Show the gauge, flow diagram and treemap. The isolated bar near 6 in the histogram is the 201 dead-pixel placeholder values.
   - **Section B:** move "'Very strong absorbance' starts at" from 2.5 to 2.0 and show the counts change. Read the warning aloud.
   - **Good tile:** choose a tile marked "Tile with very strong absorbance" in the sidebar for a clear above/below comparison.
6. **🧪 Background removal and cleaning.** Switch between "Asymmetric least squares" and "Rubber band" on a pixel with a broad 3400 cm⁻¹ band, and point at the green ▼ (kept), red ✕ (lost) and amber ★ (new) peak markers. This leads directly into the lab questions.
7. **📤 Upload a new sample.**
   - **Upload:** `dashboard/demo_samples/REAL_opus_tile_RN0706-5_Rep1_reg11_0.0` (a real tile), then choose "Your uploaded sample" under Data set in the sidebar to explore it on other pages.
   - **Rejection:** try the `.hdf5` from `data/samples/` to show a supported-format refusal with its reason.
8. **Export.** "Download the summary" (structured or readable version) on the upload page, or "Download these spectra as a spreadsheet file" on the spectrum explorer.
9. **🧬 Where the data came from.** The journey cards and the stage chart, then the tile's identity at every step. Point out the 261005 exclusion and the pending lab decisions.

## If the lab brings a new sample
- **Best:** an OPUS `.0` file straight from the LUMOS-II (it's parsed with the validated reader and gets a pixel map).
- **Also works:** CSV/TXT with a `wavenumber` column and one column per spectrum, or one spectrum per row with wavenumbers in the header. If the header doesn't say absorbance or transmittance, choose it in "Measurement type" before uploading; otherwise the axis is labelled "unknown".
- **Not supported:** HDF5 cubes and NPZ exports. The app explains why.
- **Limit:** 250 MB.

## Things to say about limitations
- Polymer identification isn't shown. There's no approved reference library, so no peak is labelled as a polymer.
- The preprocessing and thresholds on screen are exploratory; the lab hasn't approved them yet (seven questions are pending).
- Sample 261005 isn't shown (no validated absorbance).
- The dashboard shows a 36-tile pilot, not all 2,985 tiles. Whole-dataset QC numbers are shown separately and labelled.

## Resilience
- Each page is independent. If one fails, choose another page.
- If the local pilot files were missing, the app would still run in upload-only mode.
