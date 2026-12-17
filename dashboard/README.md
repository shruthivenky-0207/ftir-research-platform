# FTIR Lab Explorer (local dashboard)

Spectral quality control, pixel exploration and sample-level analytics for the Texas A&M FTIR microplastics platform.
**Runs entirely on this computer. It never calls AWS, Databricks or any external service.**

## Start

From the repository root (`lab-work/`):

```bash
.venv/bin/streamlit run dashboard/app.py
```

Then open http://localhost:8501. Stop it with Ctrl+C in the terminal.

`.streamlit/config.toml` keeps it local:
- It binds to `localhost` only.
- Usage statistics (telemetry) are off.
- The "Deploy" button (external hosting) is hidden.
- Uploads are limited to 250 MB.

## Data it reads (all local, produced earlier in the project)

| Source | What | Status shown |
|---|---|---|
| `data/gold/pilot_silver.parquet` | 36,864 real pixel spectra (36 stratified tiles), all three OPUS channels, read-only extract of Silver `spectra@v5` | Verified real laboratory data, raw instrument measurement |
| `data/gold/delta/` | local Phase 4 **pilot** Gold (AsLS + L2) | processed derivative, **not lab-approved** |
| `data/gold/profile_parts/` + `reports/phase4_silver_profile.json` | QC metrics measured on **all 3,056,640** Silver spectra | historical project context |
| `data/gold/silver_tiles_v4.parquet` | tile lineage (Drive id, S3 version, checksum) | provenance |

If these files are missing (for example on a fresh clone; they're git-ignored lab data), the dashboard still runs and **Sample upload** works.

## Pages (plain language, colour-coded)

1. **📋 Sample overview:** coloured summary cards, a quality ring chart, stacked "mountain range" spectra, and a clickable sample → region → tile sunburst.
2. **📈 Spectrum explorer:** four ways to draw spectra (overlay, stacked, typical spectrum with spread, density map of every pixel); guide regions; comparison with the cleaned trial run; spreadsheet export.
3. **🗺️ Pixel map explorer:** the 32 × 32 camera grid as a flat map or a rotatable 3-D landscape, plus the chosen pixel against the whole tile and a 3-D waterfall of its row. This is a measurement map, not an outline of particles.
4. **🩺 Quality check:** whole-project gauge, flow diagram, treemap of reasons and colour-zoned histogram; then exploratory limits on the current tile (ring chart, violin plot, above/below comparison). Nothing is removed and nothing is written.
5. **🧪 Background removal and cleaning:** three-step panels with markers for peaks kept (▼), lost (✕) and new (★). Labelled "Exploratory preprocessing, not laboratory-approved Gold output."
6. **📤 Upload a new sample:** Bruker `.0` files and tables (`.csv`, `.txt`, `.parquet`); quality ring chart, spread, density map, pixel map; downloadable summary. HDF5 and NPZ are refused, with the reason.
7. **🧬 Where the data came from:** journey cards from Google Drive to this dashboard, stage counts on a logarithmic scale, and the selected tile's identity at every step.
8. **📖 Glossary of terms:** every term explained in plain language.

## Demo files (`dashboard/demo_samples/`)

- `REAL_opus_tile_RN0706-5_Rep1_reg11_0.0`: a real OPUS tile (git-ignored).
- `real_silver_5_spectra_absorbance.csv`: 5 real Silver spectra as CSV (git-ignored).
- `SYNTHETIC_FIXTURE_not_lab_data.csv`: **synthetic, not lab data**; for app testing only.

## Tests

```bash
.venv/bin/python -m pytest tests/dashboard/ -q
```
