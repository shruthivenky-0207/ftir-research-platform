"""Research Overview: landing page. Every number is computed from the loaded datasets; nothing is estimated.

Full-dataset spectral statistics and the deliberately selected spectral subset are shown separately and badged.
"""

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from components import ui
from components.explainable_metric import metric_cards
from components.filters import registry
from components.masthead_data import masthead_spectrum
from components.theme import (
    INDIGO_2,
    MUTED,
    POLYMER_COLORS,
    STATUS_COLORS,
    STATUS_LABELS,
    TEAL,
    badge,
    masthead,
    pill,
)
from data import local_loader as L
from data import particle_loader as P
from intelligence import calculation_engine as E
from intelligence.metric_registry import Scope, compute

from ftir_platform.gavin import rules as R

SOURCE_PARTICLES = "Particle Analysis Dataset"
SOURCE_SPECTRA = "Processed Spectral Dataset (full)"


@st.cache_data(show_spinner="Summarising quality for the selected spectral dataset...")
def _slice_counts():
    return E.slice_counts()


@st.cache_data(show_spinner=False)
def _particle_summary() -> dict:
    d = P.particles()
    std = d[R.default_filter_mask(d)]
    likely = d[R.likely_microplastic_mask(d)]
    scored = (
        d[d["quality_available"].astype(bool)]
        if "quality_available" in d
        else d[d["spectral_quality"].notna()]
    )
    interp = (
        (scored["spectral_quality"] >= R.DEFAULT_QUALITY_THRESHOLD).mean() * 100
        if len(scored)
        else np.nan
    )
    ident = std[std["polymer"].notna() & (std["polymer"] != R.NON_PLASTIC_LABEL)]
    comp = ident["polymer"].value_counts()
    by_loc = likely.groupby("location").size().sort_values(ascending=False)
    return {"n": len(d), "samples": d["sample"].nunique(), "locations": d["location"].nunique(),
            "likely": len(likely), "std": len(std), "scored_pct": 100 * len(scored) / len(d) if len(d) else np.nan,
            "interp_pct": interp, "comp": comp, "by_loc": by_loc,
            "failed_pct": 100 * d["failed"].astype(bool).mean()}  # fmt: skip


def _kpi(col, label: str, value: str, hint: str, accent: str, method: dict) -> None:
    col.markdown(f'<div class="card" style="--accent:{accent}"><div class="label">{label}</div>'
                 f'<div class="value">{value}</div><div class="hint">{hint}</div></div>', unsafe_allow_html=True)  # fmt: skip
    if not ui.is_presentation():
        with col.popover("Method"):
            for k, v in method.items():
                st.markdown(f"**{k}.** {v}")


def render(s, ctx):
    masthead("FTIR Research Intelligence", "Microplastics Discovery &amp; Environmental Analytics",
             "Polymer composition, spatial distribution, spectral characteristics and analytical reliability "
             "of microplastic particles measured by infrared microspectroscopy.", masthead_spectrum())  # fmt: skip
    if not P.available():
        st.info(
            "The particle analysis dataset is not loaded, so particle statistics are unavailable."
        )
        _dataset_quality()
        return
    ps = _particle_summary()
    full = E.full_silver_counts()
    n_pix = sum(full.values()) if full else None
    crit = ("Standard classification criteria: spectral quality ≥ 0.5 (particles without a quality score kept), "
            "match confidence ≥ 0.5, failed or signal-dropped measurements excluded, non-plastic hidden.")  # fmt: skip
    likely_def = (
        "Spectral quality ≥ 0.5 AND match confidence > 0.5 AND classified as a plastic polymer."
    )
    row1 = st.columns(4)
    _kpi(row1[0], "Measured particles", f"{ps['n']:,}", "segmented and spectrally measured", TEAL,
         {"Definition": "Every segmented particle with an FTIR measurement, including failed measurements.",
          "Filters": "None.", "Source": SOURCE_PARTICLES})  # fmt: skip
    _kpi(row1[1], "Identified microplastics", f"{ps['likely']:,}",
         f"{100 * ps['likely'] / ps['n']:.1f}% of measured particles", INDIGO_2,
         {"Definition": likely_def, "Denominator": f"{ps['n']:,} measured particles",
          "Note": "Fixed definition, independent of interactive filters. Particles without a quality score are not counted.",
          "Source": SOURCE_PARTICLES})  # fmt: skip
    _kpi(row1[2], "Samples", f"{ps['samples']:,}", f"from {ps['locations']} sampling locations", "#0f766e",
         {"Definition": "Distinct replicate samples with at least one measured particle.", "Source": SOURCE_PARTICLES})  # fmt: skip
    _kpi(row1[3], "Sampling locations", f"{ps['locations']:,}", "rivers, estuaries, coasts and controls", "#d97706",
         {"Definition": "Distinct sampling locations in the particle dataset (controls included).",
          "Source": SOURCE_PARTICLES})  # fmt: skip
    st.write("")
    row2 = st.columns(4)
    _kpi(row2[0], "Processed pixel spectra", f"{n_pix:,}" if n_pix else "not available", "hyperspectral FTIR pixels",
         "#0284c7", {"Definition": "Every decoded focal-plane-array pixel spectrum (32 × 32 pixels per tile).",
                     "Source": SOURCE_SPECTRA})  # fmt: skip
    _kpi(row2[1], "Classification quality", f"{ps['interp_pct']:.1f}%", "of quality-scored particles interpretable",
         "#15803d", {"Definition": "Share of quality-scored particles whose spectral quality score is ≥ 0.5.",
                     "Denominator": "particles with a quality score", "Source": SOURCE_PARTICLES})  # fmt: skip
    _kpi(row2[2], "Quality-score coverage", f"{ps['scored_pct']:.1f}%", "of particles carry a quality score",
         "#475569", {"Definition": "Particles whose classifier reported a spectral quality score.",
                     "Denominator": f"{ps['n']:,} measured particles", "Source": SOURCE_PARTICLES})  # fmt: skip
    _kpi(row2[3], "Standard criteria pass", f"{ps['std']:,}", f"{100 * ps['std'] / ps['n']:.1f}% of measured particles",
         "#9d174d", {"Definition": crit, "Source": SOURCE_PARTICLES})  # fmt: skip

    _highlights(ps)
    d = P.particles()
    std = d[R.default_filter_mask(d)]
    c1, c2 = st.columns([3, 2])
    with c1:
        _map(std)
    with c2:
        _composition(ps["comp"])
    c3, c4 = st.columns(2)
    with c3:
        _sizes(d[R.likely_microplastic_mask(d)])
    with c4:
        _top_locations(d[R.likely_microplastic_mask(d)])
    _dataset_quality()
    if ui.is_technical():
        _technical_inventory()


def _highlights(ps: dict) -> None:
    comp = ps["comp"]
    if comp.empty:
        return
    tot = comp.sum()
    top = comp.index[0]
    second = comp.index[1] if len(comp) > 1 else None
    loc = ps["by_loc"].index[0].replace("_", " ") if len(ps["by_loc"]) else None
    items = [f"<b>{top}</b> is the most frequent polymer: {100 * comp.iloc[0] / tot:.1f}% of identified plastic particles"
             + (f", followed by <b>{second}</b> ({100 * comp.iloc[1] / tot:.1f}%)." if second else ".")]  # fmt: skip
    if loc:
        items.append(
            f"<b>{loc}</b> has the most identified microplastics ({int(ps['by_loc'].iloc[0]):,} particles)."
        )
    items.append(
        f"{ps['failed_pct']:.1f}% of particle measurements failed or lost signal and are excluded from composition."
    )
    st.markdown('<div class="insight"><b>Research highlights</b> (standard classification criteria)<ul style="margin:6px 0 0 0">'
                + "".join(f"<li>{t}</li>" for t in items) + "</ul></div>", unsafe_allow_html=True)  # fmt: skip


def _map(std: pd.DataFrame) -> None:
    geo = P.locations_geo()
    g = (
        std.groupby("location")
        .agg(particles=("particle_id", "size"))
        .reset_index()
        .merge(geo, on="location", how="left")
    )
    dom = (std[std["polymer"].notna() & (std["polymer"] != R.NON_PLASTIC_LABEL)].groupby("location")["polymer"]
           .agg(lambda x: x.value_counts().index[0]))  # fmt: skip
    g["dominant polymer"] = g["location"].map(dom).fillna("none identified")
    loc = g.dropna(subset=["lat", "lon"])
    fig = px.scatter_geo(loc, lat="lat", lon="lon", size="particles", color="dominant polymer", hover_name="location",
                         hover_data={"particles": ":,", "lat": False, "lon": False}, size_max=28,
                         color_discrete_map={**POLYMER_COLORS, "none identified": "#94a3b8"},
                         title="Sampling locations<br><sup>marker size: particles meeting standard criteria; colour: dominant polymer</sup>")  # fmt: skip
    fig.update_geos(projection_type="natural earth", showcountries=True, countrycolor="#e2e8f0", showland=True,
                    landcolor="#f1f5f9", showocean=True, oceancolor="#ffffff", coastlinecolor="#cbd5e1",
                    lataxis_range=[-40, 60], lonaxis_range=[-130, 50])  # fmt: skip
    fig.update_traces(marker=dict(line=dict(width=0.6, color="white"), opacity=0.9))
    fig.update_layout(
        height=430, margin=dict(l=0, r=0, t=40, b=0), legend_title_text="Dominant polymer"
    )
    st.plotly_chart(fig, width="stretch")
    missing = sorted(set(g["location"]) - set(loc["location"]))
    if missing and not ui.is_presentation():
        st.caption(
            f"Not mapped (no recorded coordinates): {', '.join(m.replace('_', ' ') for m in missing)}."
        )


def _composition(comp: pd.Series) -> None:
    if comp.empty:
        return
    order = R.sort_polymers(comp.index)[::-1]
    tot = comp.sum()
    fig = go.Figure(go.Bar(y=order, x=[100 * comp[p] / tot for p in order], orientation="h",
                           marker_color=[POLYMER_COLORS.get(p, "#94a3b8") for p in order],
                           customdata=[int(comp[p]) for p in order],
                           hovertemplate="%{y}: %{x:.1f}% (%{customdata:,} particles)<extra></extra>",
                           text=[f"{100 * comp[p] / tot:.1f}%" for p in order], textposition="outside"))  # fmt: skip
    top = max(100 * comp.max() / tot, 1)
    fig.update_traces(cliponaxis=False)
    fig.update_layout(title=f"Polymer composition<br><sup>n = {int(tot):,} identified plastic particles</sup>", height=430,
                      xaxis=dict(title="share of identified plastic particles (%)", range=[0, top * 1.2]),
                      margin=dict(l=8, r=24, t=56, b=40))  # fmt: skip
    st.plotly_chart(fig, width="stretch")


def _sizes(likely: pd.DataFrame) -> None:
    f = likely["feret_max_um"].dropna()
    f = f[f > 0]
    if f.empty:
        return
    fig = go.Figure(go.Histogram(x=np.log10(f), nbinsx=50, marker_color=TEAL, marker_line=dict(width=0),
                                 hovertemplate="%{y:,} particles<extra></extra>"))  # fmt: skip
    ticks = [10, 20, 50, 100, 200, 500, 1000, 2000, 5000]
    fig.update_layout(title=f"Particle size<br><sup>maximum Feret diameter, identified microplastics (n = {len(f):,})</sup>",
                      height=360, xaxis=dict(title="maximum Feret diameter (µm, log scale)",
                                             tickvals=np.log10(ticks), ticktext=[str(t) for t in ticks]),
                      yaxis_title="particles", bargap=0.05)  # fmt: skip
    fig.add_vline(x=float(np.log10(f.median())), line_dash="dot", line_color=MUTED,
                  annotation_text=f"median {f.median():.0f} µm", annotation_position="top right")  # fmt: skip
    st.plotly_chart(fig, width="stretch")


def _top_locations(likely: pd.DataFrame, k: int = 12) -> None:
    lk = likely[likely["polymer"].notna()]
    if lk.empty:
        return
    top = lk["location"].value_counts().head(k).index
    t = (
        lk[lk["location"].isin(top)]
        .groupby(["location", "polymer"])
        .size()
        .rename("n")
        .reset_index()
    )
    t["location"] = t["location"].str.replace("_", " ")
    order = [x.replace("_", " ") for x in top][::-1]
    fig = px.bar(t, x="n", y="location", color="polymer", orientation="h", color_discrete_map=POLYMER_COLORS,
                 category_orders={"location": order, "polymer": R.sort_polymers(t["polymer"].unique())},
                 title=f"Locations with the most identified microplastics<br><sup>top {len(top)}, coloured by polymer</sup>")  # fmt: skip
    fig.update_layout(height=360, xaxis_title="identified microplastic particles", yaxis_title=None,
                      legend_title_text=None, margin=dict(l=8, r=8, t=60, b=40))  # fmt: skip
    st.plotly_chart(fig, width="stretch")
    if not ui.is_presentation():
        st.caption("Raw counts depend on how much material was analysed per sample. Use Location Comparison for "
                   "mass-normalised values (particles per kg).")  # fmt: skip


def _dataset_quality() -> None:
    full = E.full_silver_counts()
    st.markdown("### Spectral dataset quality")
    if full:
        fs = E.full_silver_scope()
        ha = L.profile_summary().get("high_absorbance", {})
        items = [(compute("spectrum_count", fs, counts=full), "decoded pixel spectra", "#0284c7"),
                 (compute("qc_failed_rate", fs, counts=full), f"{full['INVALID'] + full['EXCLUDED']:,} unusable or set aside", "#b91c1c"),
                 (compute("qc_warning_rate", fs, counts=full), f"{full['WARNING']:,} usable with caution", "#b45309")]  # fmt: skip
        if ha:
            items.append((compute("high_absorbance_rate", fs, counts={"above": ha["spectra_ab_max_gt_2_5"], "total": sum(full.values())}),
                          "strongest absorbance above 2.5", INDIGO_2))  # fmt: skip
        metric_cards(items)
    status_by = L.profile_summary().get("status_by_sample", {})
    if status_by:
        fig = go.Figure()
        for code in ("ELIGIBLE", "WARNING", "EXCLUDED", "INVALID"):
            lab = STATUS_LABELS[code]
            vals = [status_by[k].get(code, 0) for k in status_by]
            tot = [sum(status_by[k].values()) for k in status_by]
            fig.add_bar(y=[f"Sample {k.split('_')[0]}" for k in status_by], x=[100 * v / t for v, t in zip(vals, tot, strict=True)],
                        name=lab, orientation="h", marker_color=STATUS_COLORS[lab],
                        marker_pattern_shape={"ELIGIBLE": "", "WARNING": "/", "EXCLUDED": "x", "INVALID": "."}[code],
                        customdata=vals, hovertemplate=f"{lab}: %{{customdata:,}} spectra (%{{x:.3f}}%)<extra></extra>")  # fmt: skip
        fig.update_layout(barmode="stack", height=300, title="Spectral quality status by sample<br><sup>full dataset, share of each sample's pixel spectra</sup>",
                          xaxis_title="share of the sample's pixel spectra (%)", legend_orientation="h", legend_y=-0.35)  # fmt: skip
        st.plotly_chart(fig, width="stretch")
    if ui.is_presentation():
        return
    sl = _slice_counts() if L.available_sources()["qc_population"] else {}
    if sl:
        ss = E.local_slice_scope()
        with st.expander(
            "Selected spectral dataset (36 tiles chosen to include difficult measurements)"
        ):
            st.markdown(badge("Selected subset: not representative of the full dataset", "#7c3aed"),
                        unsafe_allow_html=True)  # fmt: skip
            metric_cards([(compute("spectrum_count", ss, counts=sl), "36 tiles × 1,024 pixels", "#7c3aed"),
                          (compute("qc_failed_rate", ss, counts=sl), "over-sampled difficult tiles", "#7c3aed"),
                          (compute("qc_warning_rate", ss, counts=sl), "higher than the full dataset by design", "#7c3aed")],
                         per_row=3)  # fmt: skip


def _technical_inventory() -> None:
    reg = registry()
    st.markdown("### Sample inventory and processing status")
    rows = []
    for r in reg.all():
        comp = compute("sample_completeness", Scope("SAMPLE", f"Sample {r.sample_id}", "Drive inventory + Silver"),
                       expected=r.expected_opus_files, decoded=len(r.tiles))  # fmt: skip
        rows.append({"Sample": r.display_name, "Original folder": r.folder, "Source files": sum(r.file_counts.values()),
                     "OPUS files (.0)": r.expected_opus_files, "Decoded tiles": len(r.tiles), "Decoding completeness": comp.formatted(),
                     "Pixel spectra": r.n_spectra_silver, "Tiles in selected dataset": len(r.local_tiles),
                     "Processed derivative": r.gold_status})  # fmt: skip
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.markdown(" ".join([pill("Original Instrument Records: 21,265 files, checksum-verified", "#15803d"),
                          pill("Processed Spectral Dataset: 2,985 tiles decoded (1 truncated file quarantined)", "#15803d"),
                          pill("Preliminary processed spectra: pilot only, pending laboratory decisions", "#b45309"),
                          pill("Sample 261005: no original OPUS files", "#64748b")]), unsafe_allow_html=True)  # fmt: skip
    prov = P.provenance() if P.available() else {}
    if prov:
        st.caption(f"Analysis version {prov['rules']} · dataset build {prov['gold_run']}")
