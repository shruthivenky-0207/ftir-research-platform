import numpy as np
import pandas as pd
import streamlit as st
from components.charts import donut_figure, ridgeline_figure, sunburst_figure
from components.metrics import provenance_badge
from components.theme import (
    STATUS_COLORS,
    STATUS_LABELS,
    STRATUM_LABELS,
    cards,
    intro,
    pill,
    pixel_name,
)
from data import local_loader as L

from ftir_platform.gold.configuration import QCConfig
from ftir_platform.gold.spectral_qc import classify, spectrum_metrics


@st.cache_data(show_spinner=False)
def tile_status_counts(_s, key: str) -> dict:
    status, _ = classify(spectrum_metrics(np.asarray(_s.spectra), _s.axis), QCConfig())
    counts = pd.Series(status).map(STATUS_LABELS).value_counts()
    return {k: int(counts.get(k, 0)) for k in STATUS_COLORS if counts.get(k, 0)}


def render(s, ctx):
    st.subheader("Selected tile at a glance")
    intro("A quick summary of the measurement you selected in the left panel: where it comes from, how many spectra "
          "it holds, which infrared range was measured, and how many spectra pass the automatic quality check.")  # fmt: skip
    provenance_badge(s)
    ax = s.axis_summary()
    m = s.meta
    sample = m["sample"].iloc[0] if "sample" in m else s.name
    region = m["region"].iloc[0] if "region" in m else "not recorded"
    tile = m["tile"].iloc[0] if "tile" in m else s.name
    cards([
        ("Sample", sample.split("_", 1)[-1].replace("_", " "), f"identifier {sample}", "#1f6f8b"),
        ("Region of the filter", region.rsplit("_", 1)[-1].replace("reg", "Region "), "area imaged as many tiles", "#6d4c9f"),
        ("Camera tile (instrument file)", tile.rsplit("_", 1)[-1] if "_" in tile else tile, tile, "#2a8c82"),
        ("Spectra in this selection", f"{s.n:,}", "one per pixel" if s.has_coordinates() else "one per column or row", "#c8326b"),
        ("Infrared range measured", f"{ax['max_cm1']:,.0f} → {ax['min_cm1']:,.0f}", "waves per centimetre (cm⁻¹)", "#c98a1b"),
        ("Points in each spectrum", f"{ax['n_points']:,}", f"one every {ax['spacing_cm1']:.2f} cm⁻¹" if ax["spacing_cm1"] else "", "#3a9bc1"),
        ("Pixel grid", "32 × 32" if s.has_coordinates() else "no positions", "rows × columns of the infrared camera", "#a8285a"),
        ("What the values are", s.y_label.split(" (")[0], "raw instrument measurement" if s.processing.startswith("raw") else "processed values", "#6e8b2a"),
    ])  # fmt: skip

    left, right = st.columns([1, 1.25])
    if s.value_kind == "absorbance":
        counts = tile_status_counts(s, f"{s.name}-{s.n}")
        ready = counts.get("Ready for analysis", 0)
        left.plotly_chart(donut_figure(counts, "Automatic quality check for this selection",
                                       f"{100 * ready / max(s.n, 1):.0f}%<br>ready"), width="stretch")  # fmt: skip
    else:
        left.info(
            "The automatic quality check works on absorbance. Choose 'Absorbance' under *What to show*."
        )
    step = max(1, s.n // 6)
    picks = list(range(0, s.n, step))[:6]
    names = [
        pixel_name(m.pixel_row[i], m.pixel_col[i]) if s.has_coordinates() else str(i) for i in picks
    ]
    right.plotly_chart(ridgeline_figure(s.axis, [(n, s.spectra[i]) for n, i in zip(names, picks, strict=True)],
                                        "Six spectra from across the tile, stacked like a mountain range", s.y_label.split(" (")[0]),
                       width="stretch")  # fmt: skip

    st.subheader("How far this data has travelled through the project")
    if ctx.get("kind") == "pilot":
        st.markdown(" ".join([
            pill("Original file safely stored", "#4f7a28"), pill("Decoded and checked", "#4f7a28"),
            pill("◐ Cleaned in a trial run (not yet approved)", "#c98a1b"), pill("Plastic identification not available yet", "#8a979a"),
        ]), unsafe_allow_html=True)  # fmt: skip
        st.caption(
            "Plastic identification needs a laboratory-approved library of reference spectra, which hasn't been provided yet."
        )
    else:
        st.markdown(
            pill(
                "Uploaded on this computer only; not part of the project's stored data", "#c98a1b"
            ),
            unsafe_allow_html=True,
        )

    if ctx.get("kind") == "pilot":
        st.subheader("All tiles available in this dashboard")
        idx = ctx["index"]
        t = idx.groupby(["sample", "region", "stratum"]).size().rename("n").reset_index()
        ids, labels, parents, values = [], [], [], []
        for smp, g in t.groupby("sample"):
            ids.append(smp)
            labels.append(smp.split("_", 1)[-1].replace("_", " "))
            parents.append("")
            values.append(int(g.n.sum()))
            for reg, gr in g.groupby("region"):
                rid = f"{smp}/{reg}"
                ids.append(rid)
                labels.append(reg.rsplit("_", 1)[-1].replace("reg", "Region "))
                parents.append(smp)
                values.append(int(gr.n.sum()))
                for r in gr.itertuples():
                    ids.append(f"{rid}/{r.stratum}")
                    labels.append(STRATUM_LABELS.get(r.stratum, r.stratum))
                    parents.append(rid)
                    values.append(int(r.n))
        st.plotly_chart(sunburst_figure(ids, labels, parents, values,
                                        "Sample → region → kind of tile (click a slice to zoom in)"), width="stretch")  # fmt: skip
        summ = L.profile_summary()
        if summ:
            st.caption(f"This dashboard holds {len(idx):,} of the project's {summ.get('n_spectra', 0):,} spectra "
                       f"({idx.source_sha256.nunique()} of {summ.get('n_tiles', 0):,} tiles), picked to include clean tiles, "
                       "difficult tiles and random tiles. The third sample (261005) is not included because its absorbance "
                       "can't yet be calculated reliably.")  # fmt: skip
