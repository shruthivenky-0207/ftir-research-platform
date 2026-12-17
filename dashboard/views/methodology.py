"""Analytical Methodology: the criteria behind every particle and spectral statistic, with attribution."""

import streamlit as st
from components.theme import page_header

from ftir_platform.gavin import GAVIN_COMMIT
from ftir_platform.gavin import rules as R

# Verified in reports/silver_v2/gavin_parity.json (port compared with the reference implementation's outputs).
PARITY = {"particles": 89_799, "shape_particles": 918, "samples": 136}


def render(s, ctx):
    page_header("Analytical Methodology", "Scientific Records")
    t1, t2, t3, t4 = st.tabs(["Particle identification", "Normalisation and morphology", "Spectral quality",
                              "Attribution and verification"])  # fmt: skip
    with t1:
        st.markdown(f"""
| Step | Criterion |
|---|---|
| Polymer assignment | Class with the highest classifier probability ({len(R.POLYMER_CLASSES)} polymer classes and {len(R.NON_PLASTIC_CLASSES)} non-plastic classes) |
| Match confidence | The probability of the assigned class |
| Failed measurement | Classifier reports *failed* or *signal dropped*; counted in totals, never in composition |
| Spectral quality | Classifier *interpretable* probability; particles without a score are reported separately |
| **Standard classification criteria** | quality ≥ {R.DEFAULT_QUALITY_THRESHOLD} (unscored kept), confidence ≥ {R.DEFAULT_CONFIDENCE_THRESHOLD}, failed excluded, non-plastic hidden |
| **Identified microplastic** | quality ≥ 0.5 **and** confidence > 0.5 **and** a plastic polymer (fixed; unscored not counted) |
| Non-plastic / other | Cellulose, cellulose acetate, digested tissue, protein, sand and insect fragments |
""")  # fmt: skip
        st.caption(
            "Interactive filters change what is displayed; they never modify the underlying records."
        )
    with t2:
        st.markdown(f"""
| Quantity | Method |
|---|---|
| Particles per kg | Identified plastic particles ÷ analysed sample mass. Sediment: {R.DEFAULT_SAMPLE_MASS_KG} kg per sample. Costa Rica water samples: {R.COSTA_RICA_UNIT_G / 1000:.6f} kg per unit, with recorded unit counts |
| Area, perimeter | From each region's segmentation mask, calibrated to µm with the region's imaging calibration (fallback ≈ {R.FALLBACK_UM_PER_PX_X:.2f} µm per image pixel) |
| Major / minor axis | Minimum-area bounding rectangle of the particle outline |
| Maximum Feret diameter | Largest distance between two outline points |
| Circularity | 4πA / P² (1 = circle) |
| Shape class | Fiber-like: aspect ratio ≥ {R.FIBER_ASPECT_RATIO_THRESHOLD:g}; Elongated: ≥ 1.5; Irregular: circularity < 0.6; otherwise Round/compact |
| Duplicate particles | Particles repeated across tile boundaries are counted once |
| Re-run flags | Fewer than {R.LOW_PARTICLES} particles, under {R.LOW_SCORED_PCT:g}% quality-scored, or under {R.LOW_INTERPRETABLE_PCT:g}% interpretable |
""")  # fmt: skip
    with t3:
        st.markdown("""
| Status | Rule (per pixel spectrum) |
|---|---|
| Ready for analysis | No flag raised |
| Usable with caution | Any of: maximum absorbance > 2.5 in individual bands; noisy saturated bands (noise > 5 × quiet-region noise); minimum absorbance < −0.1 (negative absorbance); signal-to-noise < 10; CO₂ excess > 0.05 absorbance units |
| Set aside (too opaque) | Absorbance > 2.5 at 50% or more of the wavenumber points (opaque pixel) |
| Unusable | Non-finite values, a flat response (peak-to-peak < 10⁻⁶), an invalid axis, or insufficient spectral coverage (< 2,000 cm⁻¹) |

Noise is measured in the 1,950–2,150 cm⁻¹ quiet region; signal is the stronger of the C–H stretch (2,800–3,100 cm⁻¹)
and fingerprint (1,200–1,800 cm⁻¹) maxima above the quiet-region median. Water-vapour roughness is recorded but not
used as a rule (no vapour reference spectrum is available).

Pixel spectra are background-referenced absorbance on a single wavenumber grid (3,996–1,200 cm⁻¹, 882 points).
Particle spectra are background-subtracted upstream by the laboratory pipeline (inpainting for particles ≤ 55 µm,
annular reference ring for larger particles). Preprocessing shown in the Preprocessing Laboratory is exploratory and
is not a laboratory-approved method.
""")
    with t4:
        st.markdown(f"""
**Particle identification criteria.** The classification, filtering, normalisation and morphology rules reproduce the
laboratory's microplastic dashboard developed by **Gavin Moore** (version 4, revision `{GAVIN_COMMIT[:7]}`).

**Verification.** The implementation was compared with the reference implementation's own outputs:

| Check | Records | Mismatches |
|---|---|---|
| Polymer, confidence, plastic flag, failed / signal-dropped, spectral quality | {PARITY['particles']:,} particles | 0 |
| Area, perimeter, axes, aspect ratio, circularity, Feret diameter | {PARITY['shape_particles']:,} particles | 0 (differences ≤ 10⁻¹² from floating point) |
| Per-sample summary | {PARITY['samples']} samples | 0 |

Samples processed after the published dataset use the same criteria; no reference output exists for them.
""")  # fmt: skip
