"""Particle overview: Gavin's home page calculations in the lab-explorer style (Gold particle tables)."""

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from components import particle_filters as PF
from components import ui
from components.theme import POLYMER_COLORS, cards, intro, pill
from data import particle_loader as P

from ftir_platform.gavin import rules as R


def render(s, ctx):
    st.header("Particle Analytics")
    if not P.available():
        PF.unavailable_notice()
        return
    scope, df = PF.render()
    intro("Every segmented particle across all sampling locations, using <b>Gavin's dashboard rules</b> exactly "
          "(polymer = highest classifier probability; failed or signal-dropped measurements never counted; quality and "
          "confidence filters from the sidebar). Includes Gavin's released dataset and the new Bronze samples "
          "(RN0706-4, -5, -11) processed with the same rules. Numbers react to the sidebar filters.")  # fmt: skip
    likely = df[R.likely_microplastic_mask(df)]
    cards([
        ("Locations", f"{df['location'].nunique():,}", "with particles after filters", "#1f6f8b"),
        ("Samples", f"{df['sample'].nunique():,}", "replicate measurements", "#2a8c82"),
        ("Identified particles", f"{int(df['polymer'].notna().sum()):,}", "received a polymer/material class", "#6d4c9f"),
        ("Likely microplastics", f"{len(likely):,}", "quality ≥ 0.5 AND match > 0.5 AND plastic", "#a8285a"),
    ])  # fmt: skip
    st.caption(PF.n_caption(df) + " · 'Likely microplastics' uses a fixed 0.5/0.5 definition, independent of the sliders, "
               "and does not count particles without a quality score.")  # fmt: skip
    new = df[df["sample"].str.contains("RN0706", na=False)]
    if len(new):
        st.markdown(pill(f"Newly processed samples: {new['sample'].nunique()}, {len(new):,} particles after filters", "#0f766e"),
                    unsafe_allow_html=True)  # fmt: skip

    c1, c2 = st.columns([3, 2])
    with c1:
        geo = P.locations_geo()
        per = df.groupby("location").size().rename("particles").reset_index()
        g = per.merge(geo, on="location", how="left")
        located = g.dropna(subset=["lat", "lon"])
        fig = px.scatter_geo(located, lat="lat", lon="lon", size="particles", hover_name="location",
                             hover_data={"particles": ":,", "lat": False, "lon": False}, projection="natural earth",
                             title="Where the particles come from (marker size = particles after filters)")  # fmt: skip
        fig.update_traces(marker=dict(color="#1f6f8b", line=dict(width=0.5, color="white")))
        fig.update_layout(height=420, margin=dict(l=0, r=0, t=40, b=0))
        st.plotly_chart(fig, width="stretch")
        missing = sorted(set(g["location"]) - set(located["location"]))
        if missing:
            st.caption(
                "No coordinates (not drawn): "
                + ", ".join(missing)
                + ". Coordinates come from Gavin's locations table."
            )
    with c2:
        comp = df[df["polymer"].notna()]["polymer"].value_counts()
        order = R.sort_polymers(comp.index)
        fig = go.Figure(go.Pie(labels=order, values=[int(comp[p]) for p in order], hole=0.55,
                               marker_colors=[POLYMER_COLORS.get(p, "#999") for p in order], sort=False))  # fmt: skip
        fig.update_layout(title="Polymer mix of identified particles", height=420, margin=dict(l=0, r=0, t=40, b=0),
                          annotations=[dict(text=f"{int(comp.sum()):,}<br>particles", showarrow=False)])  # fmt: skip
        st.plotly_chart(fig, width="stretch")

    st.subheader("Samples")
    st.caption(
        "One row per sample, recomputed from the current filters (Gavin's sample summary). Click a header to sort."
    )
    summ = R.build_sample_summary(df) if len(df) else pd.DataFrame()
    if summ.empty:
        st.info("No samples match the current filters.")
    else:
        cols = {"location": "Location", "sample": "Sample", "sample_date": "Date", "n_particles": "Particles",
                "top_polymers": "Top 3 polymers", "median_area_um2": "Median area (µm²)",
                "pct_interpretable": "% Interpretable", "pct_quality_scored": "% Quality-scored",
                "refinement_complete": "Refinement complete"}  # fmt: skip
        show = summ[list(cols)].rename(columns=cols)
        st.dataframe(show, hide_index=True, width="stretch",
                     column_config={"Median area (µm²)": st.column_config.NumberColumn(format="%.0f"),
                                    "% Interpretable": st.column_config.NumberColumn(format="%.1f%%"),
                                    "% Quality-scored": st.column_config.NumberColumn(format="%.1f%%")})  # fmt: skip
        st.download_button(
            "Download sample table (CSV)",
            show.to_csv(index=False),
            "samples_overview.csv",
            "text/csv",
        )
    with st.expander("Data notes (how these numbers are made)"):
        st.markdown(
            "- **Polymer** = the class with the highest classifier probability; **confidence** = that probability.\n"
            "- **Shape metrics** (area, perimeter, aspect ratio, circularity, Feret diameter) come from each region's "
            "segmentation mask, calibrated to microns by the region's imaging file (~2.09 µm per image pixel).\n"
            "- **Spectral quality** is the classifier's 'interpretable' score; '% Interpretable' is computed only among "
            "particles that have a score.\n"
            "- **Failed** particles (spectrum unclassifiable or signal dropped) count toward totals but never toward "
            "composition.\n"
            "- **Non-plastic/Other** groups cellulose, cellulose acetate, digested tissue, protein, sand and insect "
            "fragments; hidden unless enabled in the sidebar.\n"
            "- Background subtraction of particle spectra happens upstream in the lab pipeline (inpainting ≤ 55 µm, "
            "annular ring > 55 µm), not in this dashboard.")  # fmt: skip
    log = P.load_log()
    if log and ui.is_technical():
        with st.expander(f"Loader log ({len(log)} entries)"):
            st.text("\n".join(log[-200:]))
