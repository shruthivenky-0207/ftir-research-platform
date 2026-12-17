"""Compare locations: Gavin's Compare Locations calculations in the lab-explorer style (Gold particle tables)."""

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from components import particle_filters as PF
from components.theme import PALETTE, POLYMER_COLORS, intro
from data import particle_loader as P

from ftir_platform.gavin import rules as R

SHAPE_COLORS = dict(zip(R.SHAPE_ORDER, ["#1f6f8b", "#2a8c82", "#c98a1b", "#a8285a"], strict=True))


def render(s, ctx):
    st.header("Location Comparison")
    if not P.available():
        PF.unavailable_notice()
        return
    scope, df = PF.render()
    intro("Side-by-side comparison of sampling locations with <b>Gavin's formulas</b>: plastics per kilogram use each "
          "sample's own mass (100 g sediment; Costa Rica water samples by collection volume), composition is the share "
          "of classified particles, and shapes come from the segmentation masks.")  # fmt: skip
    locations = sorted(df["location"].unique())
    if not locations:
        st.info("No particles match the current filters.")
        return
    t1, t2, t3, t4, t5 = st.tabs(["Plastics per location", "Polymer composition", "Size distributions",
                                  "Particle shapes", "Differences at a glance"])  # fmt: skip

    per_sample, agg = R.plastics_per_location(scope, df)
    with t1:
        unit = st.radio(
            "Show", ["Per kg of sample", "Total counts"], horizontal=True, key="cmp_unit"
        )
        col = "per_kg" if unit.startswith("Per") else "n_plastics"
        a = agg.sort_values(col)
        colours = np.where(
            a["oil_separated"], "#f2c12e", np.where(a["is_water"], "#3a9bc1", "#1f6f8b")
        )
        fig = go.Figure(go.Bar(x=a[col], y=a["location"], orientation="h", marker_color=colours,
                               customdata=np.stack([a["n_plastics"], a["mass_kg"], a["n_samples"]], axis=1),
                               hovertemplate="<b>%{y}</b><br>%{x:,.1f}<br>plastics: %{customdata[0]:,}"
                                             "<br>mass: %{customdata[1]:.3f} kg<br>samples: %{customdata[2]}<extra></extra>"))  # fmt: skip
        fig.update_layout(height=max(380, 24 * len(a) + 120), xaxis_title="Identified plastic particles per kg"
                          if col == "per_kg" else "Identified plastic particles", yaxis_title=None,
                          title="Identified plastic particles per location")  # fmt: skip
        st.plotly_chart(fig, width="stretch")
        st.caption("Indigo = 100 g sediment · sky blue = Costa Rica water (32 oz units by weight) · yellow = every sample "
                   "oil-separated. Mass is summed per sample, then per location (not a flat ×10).")  # fmt: skip
        st.dataframe(a.rename(columns={"location": "Location", "n_plastics": "Plastics", "mass_kg": "Mass (kg)",
                                       "n_samples": "Samples", "per_kg": "Per kg", "is_water": "Water sample",
                                       "oil_separated": "Oil-separated"}), hide_index=True, width="stretch")  # fmt: skip

    with t2:
        norm = st.toggle("Normalize to 100%", value=True, key="cmp_norm")
        comp = R.polymer_composition(df, per_sample)
        order = R.sort_polymers(comp["polymer"].dropna().unique())
        val = "pct" if norm else "per_kg"
        c = comp.dropna(subset=[val])
        fig = px.bar(c, x=val, y="location", color="polymer", orientation="h", color_discrete_map=POLYMER_COLORS,
                     category_orders={"polymer": order},
                     labels={"pct": "% of classified particles", "per_kg": "Microplastic particles per kg",
                             "location": "", "polymer": "Polymer"})  # fmt: skip
        fig.update_layout(height=max(380, 24 * c["location"].nunique() + 140), barmode="stack", legend_orientation="h",
                          legend_y=-0.15, title="Polymer composition")  # fmt: skip
        st.plotly_chart(fig, width="stretch")
        st.markdown(
            "**Composition radar** - overlay locations to see composition differences at a glance."
        )
        pick = st.multiselect(
            "Locations on the radar",
            locations,
            default=locations[:3],
            key="cmp_radar",
            max_selections=8,
        )
        if pick:
            axes = R.sort_polymers(
                df[df["location"].isin(pick) & df["polymer"].notna()]["polymer"].unique()
            )
            rf = go.Figure()
            for i, loc in enumerate(pick):
                sub = df[(df["location"] == loc) & df["polymer"].notna()]
                if sub.empty:
                    continue
                pct = sub.groupby("polymer").size() / len(sub) * 100
                r = [float(pct.get(p, 0.0)) for p in axes]
                rf.add_trace(go.Scatterpolar(r=r + r[:1], theta=axes + axes[:1], name=loc, fill="toself", opacity=0.55,
                                             line_color=PALETTE[i % len(PALETTE)]))  # fmt: skip
            rf.update_layout(polar=dict(radialaxis=dict(ticksuffix="%")), height=520)
            st.plotly_chart(rf, width="stretch")

    with t3:
        metric = st.radio("Size measure", ["area_um2", "feret_max_um"], horizontal=True, key="cmp_size",
                          format_func=lambda c: "Area (µm²)" if c == "area_um2" else "Max Feret diameter (µm)")  # fmt: skip
        log_x = st.checkbox("Logarithmic size axis", value=True, key="cmp_size_log")
        lab = "Area (µm²)" if metric == "area_um2" else "Max Feret diameter (µm)"
        fig = go.Figure()
        for i, loc in enumerate(locations):
            v = df.loc[df["location"] == loc, metric]
            curve = R.kde_curve(v, log_x)
            if curve is None:
                continue
            gsd = R.geometric_standard_deviation(v)
            fig.add_trace(go.Scatter(x=curve[0], y=curve[1], mode="lines", name=loc,
                                     line=dict(width=2, color=PALETTE[i % len(PALETTE)]),
                                     hovertemplate=f"<b>{loc}</b><br>{lab}: %{{x:,.0f}}<br>GSD: "
                                                   f"{'n/a' if gsd is None else f'{gsd:.2f}'}<extra></extra>"))  # fmt: skip
        if log_x:
            fig.update_xaxes(type="log")
        fig.update_layout(height=460, xaxis_title=lab, yaxis_title="Relative density (each curve sums to 1)",
                          title="Size distributions (smoothed)")  # fmt: skip
        st.plotly_chart(fig, width="stretch")
        st.caption("Each curve integrates to 1, so locations compare by shape, not by particle count. "
                   "GSD = geometric standard deviation (spread on a log scale).")  # fmt: skip

    with t4:
        morph = df[df["aspect_ratio"].notna() & df["circularity"].notna()].copy()
        if morph.empty:
            st.info("No particles with shape metrics match the current filters.")
        else:
            morph["shape_class"] = R.shape_class(morph["aspect_ratio"], morph["circularity"])
            sc = morph.groupby(["location", "shape_class"]).size().reset_index(name="n")
            sc["pct"] = sc["n"] / sc.groupby("location")["n"].transform("sum") * 100
            fig = px.bar(sc, x="pct", y="location", color="shape_class", orientation="h", color_discrete_map=SHAPE_COLORS,
                         category_orders={"shape_class": R.SHAPE_ORDER},
                         labels={"pct": "% of particles with shape data", "location": "", "shape_class": "Shape"})  # fmt: skip
            fig.update_layout(
                height=max(380, 24 * sc["location"].nunique() + 120),
                barmode="stack",
                title="Particle shapes",
            )
            st.plotly_chart(fig, width="stretch")
            st.caption(f"Fiber-like = aspect ratio ≥ {R.FIBER_ASPECT_RATIO_THRESHOLD:.0f} · elongated = aspect ratio ≥ 1.5 · "
                       "irregular = circularity < 0.6 · otherwise round/compact.")  # fmt: skip

    with t5:
        glance = R.differences_at_a_glance(df, scope, locations)
        st.dataframe(glance, hide_index=True, width="stretch",
                     column_config={"Median area (µm²)": st.column_config.NumberColumn(format="%.0f"),
                                    "Fiber-like %": st.column_config.NumberColumn(format="%.1f%%"),
                                    "% Noisy spectra": st.column_config.NumberColumn(format="%.1f%%")})  # fmt: skip
        st.caption("% Noisy spectra uses quality-scored particles before the quality/confidence/size/polymer filters "
                   "(noisy = quality < 0.5).")  # fmt: skip
        c1, c2 = st.columns(2)
        c1.download_button(
            "Download this table (CSV)",
            glance.to_csv(index=False),
            "compare_locations_glance.csv",
        )
        c2.download_button(
            "Download filtered particles (CSV)", df.to_csv(index=False), "filtered_particles.csv"
        )
        st.caption(PF.n_caption(df))
    _ = pd  # keep import for type clarity
