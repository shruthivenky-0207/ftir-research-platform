"""Location deep dive: Gavin's Location Deep Dive in the lab-explorer style (Gold particle tables + bundle images)."""

import base64

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from components import particle_filters as PF
from components.theme import POLYMER_COLORS, WAVENUMBER_AXIS, cards, intro
from data import particle_loader as P
from views.particle_explorer import open_particle

from ftir_platform.gavin import rules as R


def _img_uri(path) -> tuple[str, int, int]:
    from PIL import Image

    with Image.open(path) as im:
        w, h = im.size
    return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode(), w, h


def render(s, ctx):
    st.header("Location Profiles")
    if not P.available():
        PF.unavailable_notice()
        return
    scope, df = PF.render()
    locs = sorted(df["location"].unique())
    if not locs:
        st.info("No particles match the current filters.")
        return
    loc = st.selectbox(
        "Location", locs, key="dd_location", format_func=lambda x: x.replace("_", " ")
    )
    g = df[df["location"] == loc]
    gs = scope[scope["location"] == loc]
    intro(f"Everything measured at <b>{loc}</b>, with Gavin's rules and the sidebar filters. "
          "Particle spectra are the lab pipeline's background-subtracted spectra; images are the region mosaics.")  # fmt: skip
    per_sample, agg = R.plastics_per_location(gs, g)
    pk = float(agg["per_kg"].iloc[0]) if len(agg) else float("nan")
    cards([("Samples", f"{g['sample'].nunique()}", "replicates at this location", "#2a8c82"),
           ("Particles shown", f"{len(g):,}", f"of {len(gs):,} in scope", "#1f6f8b"),
           ("Plastics per kg", "n/a" if np.isnan(pk) else f"{pk:,.0f}", "identified plastics ÷ sample mass", "#a8285a"),
           ("Median area", f"{g['area_um2'].median():,.0f} µm²" if g["area_um2"].notna().any() else "n/a",
            "from segmentation masks", "#6d4c9f")])  # fmt: skip

    t1, t2, t3, t4, t5 = st.tabs(["Per-sample breakdown", "Size & shape", "Particle table",
                                  "Spectra by polymer", "Region viewer"])  # fmt: skip
    samples = sorted(g["sample"].unique())
    with t1:
        cl = g[g["polymer"].notna()]
        if cl.empty:
            st.info("No classified particles here with the current filters.")
        else:
            comp = cl.groupby(["sample", "polymer"]).size().reset_index(name="n")
            order = R.sort_polymers(comp["polymer"].unique())
            fig = px.bar(comp, x="n", y="sample", color="polymer", orientation="h", color_discrete_map=POLYMER_COLORS,
                         category_orders={"polymer": order, "sample": samples},
                         labels={"n": "Particles", "sample": "", "polymer": "Polymer"})  # fmt: skip
            fig.update_layout(
                height=max(300, 44 * len(samples) + 100),
                barmode="stack",
                title="Polymers in each sample",
            )
            st.plotly_chart(fig, width="stretch")
            summ = R.build_sample_summary(g)
            st.dataframe(summ[["sample", "n_particles", "n_failed", "n_regions_imaged", "top_polymers", "median_area_um2",
                               "pct_interpretable", "pct_quality_scored"]], hide_index=True, width="stretch")  # fmt: skip
    with t2:
        m = st.radio("Measure", ["feret_max_um", "area_um2", "aspect_ratio", "circularity"], horizontal=True, key="dd_m",
                     format_func={"feret_max_um": "Max Feret (µm)", "area_um2": "Area (µm²)",
                                  "aspect_ratio": "Aspect ratio", "circularity": "Circularity"}.get)  # fmt: skip
        sub = g[g[m].notna() & g["polymer"].notna()]
        if sub.empty:
            st.info("No shape measurements for these particles.")
        else:
            order = R.sort_polymers(sub["polymer"].unique())
            fig = px.box(sub, x="polymer", y=m, color="polymer", color_discrete_map=POLYMER_COLORS, points="outliers",
                         category_orders={"polymer": order}, log_y=m in ("feret_max_um", "area_um2"),
                         title="Size and shape by polymer")  # fmt: skip
            fig.update_layout(height=460, showlegend=False)
            st.plotly_chart(fig, width="stretch")
            st.caption(PF.n_caption(sub))
    with t3:
        cols = ["sample", "region", "particle_id", "polymer", "polymer_confidence", "spectral_quality", "failed",
                "area_um2", "feret_max_um", "aspect_ratio", "circularity"]  # fmt: skip
        tbl = g[cols].reset_index(drop=True)
        cc = st.column_config
        ev = st.dataframe(tbl, hide_index=True, width="stretch", height=420, on_select="rerun",
                          selection_mode="single-row", key="dd_table",
                          column_config={"sample": "Sample", "region": "Region", "particle_id": "Particle",
                                         "polymer": "Polymer",
                                         "polymer_confidence": cc.NumberColumn("Match confidence", format="%.3f"),
                                         "spectral_quality": cc.NumberColumn("Spectral quality", format="%.3f"),
                                         "failed": "Failed",
                                         "area_um2": cc.NumberColumn("Area (µm²)", format="%.0f"),
                                         "feret_max_um": cc.NumberColumn("Max Feret (µm)", format="%.1f"),
                                         "aspect_ratio": cc.NumberColumn("Aspect ratio", format="%.2f"),
                                         "circularity": cc.NumberColumn("Circularity", format="%.2f")})  # fmt: skip
        rows = ev.selection.rows if ev is not None and hasattr(ev, "selection") else []
        if rows:
            r = tbl.iloc[rows[0]]
            st.button(f"Open particle passport: {P.passport_id(r['sample'], r['region'], r['particle_id'])}",
                      type="primary", on_click=open_particle, args=(loc, r["sample"], int(r["region"]), int(r["particle_id"])),
                      key="dd_open_tbl")  # fmt: skip
        else:
            st.caption("Select a row to open that particle's passport.")
        st.download_button(
            "Download particles (CSV)", g[cols].to_csv(index=False), f"{loc}_particles.csv"
        )
    with t4:
        polys = R.sort_polymers(g["polymer"].dropna().unique())
        sel = st.multiselect("Polymers", polys, default=polys[:3], key="dd_spec_poly")
        n_max = st.slider("Spectra per polymer (most confident first)", 1, 40, 8, key="dd_spec_n")
        fig = go.Figure()
        for p in sel:
            keys = (
                g[g["polymer"] == p].sort_values("polymer_confidence", ascending=False).head(n_max)
            )
            for i, (meta, wn, y) in enumerate(P.spectra_for(loc, keys, limit=n_max)):
                fig.add_trace(go.Scatter(x=wn, y=y, mode="lines", line=dict(color=POLYMER_COLORS.get(p, "#999"), width=1),
                                         name=p, legendgroup=p, showlegend=i == 0, opacity=0.7,
                                         hovertemplate=f"{p} · {meta['sample']} r{meta['region']} #{meta['particle_id']}"
                                                       "<br>%{x:.0f} cm⁻¹: %{y:.3f}<extra></extra>"))  # fmt: skip
        fig.update_xaxes(autorange="reversed", title=WAVENUMBER_AXIS)
        fig.update_layout(
            height=480,
            yaxis_title="Absorbance (background-subtracted)",
            title="Particle spectra by polymer",
        )
        st.plotly_chart(fig, width="stretch")
    with t5:
        c1, c2 = st.columns(2)
        samp = c1.selectbox("Sample", samples, key="dd_view_sample")
        regs = sorted(g.loc[g["sample"] == samp, "region"].unique())
        if not regs:
            st.info("No particles in this sample with the current filters.")
            return
        reg = c2.selectbox("Region", regs, key="dd_view_region")
        imgs = P.region_images(loc, samp, int(reg))
        rp = g[(g["sample"] == samp) & (g["region"] == reg)]
        pos = P.positions()
        pos = pos[
            (pos["location"] == loc) & (pos["sample"] == samp) & (pos["region"] == reg)
        ].merge(rp[["particle_id", "polymer", "polymer_confidence"]], on="particle_id")
        if not imgs:
            st.info("No mosaic images are packaged for this region.")
        else:
            ch = st.radio("Image", list(imgs), horizontal=True, key="dd_channel")
            uri, w, h = _img_uri(imgs[ch])
            fig = go.Figure()
            fig.add_layout_image(dict(source=uri, x=0, y=0, sizex=w, sizey=h, xref="x", yref="y", layer="below",
                                      sizing="stretch"))  # fmt: skip
            if len(pos):
                sx, sy = w / pos["coco_w"], h / pos["coco_h"]
                for p in R.sort_polymers(pos["polymer"].dropna().unique()):
                    q = pos[pos["polymer"] == p]
                    fig.add_trace(go.Scatter(x=q["cx"] * sx[q.index], y=q["cy"] * sy[q.index], mode="markers+text",
                                             text=q["particle_id"].astype(str), textposition="top center",
                                             marker=dict(size=9, color=POLYMER_COLORS.get(p, "#999"),
                                                         line=dict(width=1, color="white")),
                                             name=p, hovertemplate=f"#%{{text}} · {p}<extra></extra>"))  # fmt: skip
            fig.update_xaxes(range=[0, w], visible=False)
            fig.update_yaxes(range=[h, 0], visible=False, scaleanchor="x")
            fig.update_layout(height=620, margin=dict(l=0, r=0, t=10, b=0), legend_orientation="h")
            st.plotly_chart(fig, width="stretch")
        pid = st.selectbox("Particle", sorted(rp["particle_id"].unique()), key="dd_particle")
        row = rp[rp["particle_id"] == pid].iloc[0]
        st.button(
            "Open particle passport",
            on_click=open_particle,
            args=(loc, samp, int(reg), int(pid)),
            key="dd_open_view",
        )
        a, b = st.columns([3, 2])
        sp = P.spectrum(loc, samp, int(reg), int(pid))
        with a:
            if sp is None:
                st.info("No spectrum packaged for this particle.")
            else:
                f = go.Figure(
                    go.Scatter(
                        x=sp[0],
                        y=sp[1],
                        mode="lines",
                        line_color=POLYMER_COLORS.get(row.polymer, "#1f6f8b"),
                    )
                )
                f.update_xaxes(autorange="reversed", title=WAVENUMBER_AXIS)
                f.update_layout(
                    height=340, yaxis_title="Absorbance", title=f"Particle #{pid} spectrum"
                )
                st.plotly_chart(f, width="stretch")
        with b:
            cp = P.class_probabilities()
            prow = cp[
                (cp["location"] == loc)
                & (cp["sample"] == samp)
                & (cp["region"] == reg)
                & (cp["run"] == pid)
            ]
            if len(prow):
                probs = prow.iloc[0].drop(
                    labels=[
                        c for c in prow.columns if c in R.NON_POLYMER_COLS or c in R.QUALITY_COLS
                    ]
                )
                probs = (
                    pd.to_numeric(probs, errors="coerce")
                    .dropna()
                    .sort_values(ascending=False)
                    .head(5)
                )
                f = go.Figure(go.Bar(x=probs.values, y=[R.POLYMER_ABBR.get(k, k) for k in probs.index], orientation="h",
                                     marker_color="#1f6f8b"))  # fmt: skip
                f.update_layout(height=230, xaxis_title="Classifier probability", yaxis_autorange="reversed",
                                title="Top classifier probabilities", margin=dict(t=40))  # fmt: skip
                st.plotly_chart(f, width="stretch")
            st.markdown(f"**Polymer:** {row.polymer or 'unclassified'} · **confidence** {row.polymer_confidence:.2f} · "
                        f"**quality** {'n/a' if pd.isna(row.spectral_quality) else f'{row.spectral_quality:.2f}'}  \n"
                        f"**Area** {row.area_um2:,.0f} µm² · **Feret** {row.feret_max_um:,.0f} µm · "
                        f"**aspect** {row.aspect_ratio:.2f} · **circularity** {row.circularity:.2f}")  # fmt: skip
