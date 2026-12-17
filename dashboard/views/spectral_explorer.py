"""Page 3: Spectral laboratory. Overlays, mean, difference, peaks, comparison workspace, documented export."""

import io

import numpy as np
import pandas as pd
import streamlit as st
from components.charts import (
    add_regions,
    density_map_figure,
    ridgeline_figure,
    spectrum_figure,
    spread_band_figure,
)
from components.linked_selection import get_context, update_context
from components.metrics import provenance_badge
from components.theme import intro, pixel_name
from data import local_loader as L
from intelligence import calculation_engine as E
from intelligence.metric_registry import REGISTRY_VERSION, Scope, compute

from ftir_platform.gold.preprocessing import peaks
from ftir_platform.gold.spectral_qc import spectrum_metrics

REGIONS = {  # plain-language guides to well-known infrared regions (not material labels)
    "Carbon dioxide from the air": (2300.0, 2380.0, "#5e6e72"),
    "Carbon–hydrogen bonds (most plastics and organics)": (2800.0, 3100.0, "#2a8c82"),
    "Water / hydroxyl (broad band)": (3100.0, 3700.0, "#3a9bc1"),
    "Filter edge (instrument range limit)": (1199.0, 1250.0, "#c8326b"),
}
VIEWS = ["Overlay of chosen pixels", "Stacked (one curve per row)", "Typical spectrum with spread",
         "Density map of every pixel", "Difference spectrum (first minus second)"]  # fmt: skip


def spectrum_labels(s):
    m = s.meta
    if s.has_coordinates():
        return [pixel_name(r, c) for r, c in zip(m.pixel_row, m.pixel_col, strict=True)]
    return [str(x) for x in m.get("spectrum_id", pd.Series(range(s.n)))]


def comparison_series(s, ctx):
    """Spectra in the shared comparison workspace, loaded from their own tiles (same channel)."""
    out = []
    for ref in get_context().comparison:
        try:
            src = (
                s
                if ctx.get("kind") == "upload" or ref.tile_id == ctx.get("sha")
                else E.tile_set(ref.tile_id, ctx.get("channel", "absorbance"))
            )
        except KeyError:
            continue
        i = E.pixel_index(src, ref.pixel_row, ref.pixel_col)
        if i is None:
            continue
        tile = src.meta.tile.iloc[0] if "tile" in src.meta else "upload"
        sid = str(src.meta.spectrum_id.iloc[i]) if "spectrum_id" in src.meta else ""
        out.append((f"{tile} · {ref.label}", src.spectra[i], ref, sid))
    return out


def export_csv(s, ctx, series, ids, rng) -> bytes:
    c = get_context()
    head = [f"# FTIR Research Intelligence export | metric registry {REGISTRY_VERSION}",
            f"# provenance: {s.provenance_label} | values: {s.y_label} | processing: {s.processing}",
            f"# scope: {'uploaded file' if ctx.get('kind') == 'upload' else 'tiles of the local Silver slice (not representative)'}",
            f"# source: {s.source_description}",
            f"# sample: {c.sample_key} | active tile sha256: {c.tile_id} | selected pixel: Row {c.pixel_row} Column {c.pixel_col}",
            f"# window of interest (cm^-1): {rng[0]:.1f}-{rng[1]:.1f} (export contains the full axis)",
            "# columns: " + " ; ".join(f"{lab} = spectrum_id {sid}" for lab, sid in ids),
            "# similarity (if present) = cosine on shared finite points; it is NOT a polymer identification or confidence"]  # fmt: skip
    df = pd.DataFrame(
        {"wavenumber_per_cm": s.axis, **{lab: np.asarray(y, float) for lab, y, *_ in series}}
    )
    buf = io.StringIO()
    buf.write("\n".join(head) + "\n")
    df.to_csv(buf, index=False)
    return buf.getvalue().encode()


def render(s, ctx):
    st.header("Spectral Explorer")
    intro("Each line is the infrared fingerprint of one pixel. The selected pixel (sidebar or map click) and every spectrum "
          "in the <b>comparison workspace</b> are drawn automatically. Wavenumber runs from high (left) to low (right). "
          "Drag to zoom, double-click to reset. Peaks are marked by a documented prominence rule; no peak is labelled as a material.")  # fmt: skip
    provenance_badge(s)
    labels = spectrum_labels(s)
    c = get_context()
    sel_label = (
        pixel_name(c.pixel_row, c.pixel_col)
        if c.pixel_row is not None and s.has_coordinates()
        else labels[0]
    )
    chosen = st.multiselect("Pixels of this tile to draw", labels, default=[sel_label] if sel_label in labels else labels[:1],
                            max_selections=12, key=f"se_pick_{c.tile_id}_{sel_label}")  # fmt: skip
    c1, c2, c3 = st.columns([1.4, 1, 1.4])
    view = c1.radio("How to draw them", VIEWS, index=0, key="se_view")
    show_regions = c2.toggle("Guide regions", value=True)
    show_mean = c2.toggle("Average of all pixels", value=False)
    show_peaks = c2.toggle("Mark detected peaks (first curve)", value=False)
    lo, hi = float(s.axis.min()), float(s.axis.max())
    rng = c3.slider(
        "Wavenumber window of interest (cm⁻¹)", lo, hi, c.wn_range or (lo, hi), key="se_rng"
    )
    update_context(wn_range=None if rng == (lo, hi) else (float(rng[0]), float(rng[1])))
    sel = [labels.index(x) for x in chosen]
    series = [(labels[i], s.spectra[i]) for i in sel]
    ids = [
        (labels[i], str(s.meta.spectrum_id.iloc[i]) if "spectrum_id" in s.meta else str(i))
        for i in sel
    ]
    for lab, y, ref, sid in comparison_series(s, ctx):
        same_tile = ctx.get("kind") == "upload" or ref.tile_id == ctx.get("sha")
        if same_tile and ref.label in chosen:
            continue
        series.append((f"Comparison: {lab}", y, {"dash": "dash"}))
        ids.append((f"Comparison: {lab}", sid))
    if show_mean and s.n:
        with np.errstate(all="ignore"):
            series.append((f"Average of all {s.n:,} pixels", np.nanmean(np.asarray(s.spectra, float), axis=0),
                           {"color": "#142a30", "width": 3, "dash": "dot"}))  # fmt: skip
    y_name = s.y_label
    if view in (VIEWS[0], VIEWS[1], VIEWS[4]) and not series:
        st.info("Choose at least one pixel above.")
        return
    if view == VIEWS[0]:
        fig = spectrum_figure(
            s.axis, series, y_name, "Measured spectra, exactly as recorded", fill=len(series) == 1
        )
    elif view == VIEWS[1]:
        fig = ridgeline_figure(
            s.axis,
            series,
            "Measured spectra stacked so each shape is easy to see",
            y_name.split(" (")[0],
        )
    elif view == VIEWS[2]:
        fig = spread_band_figure(s.axis, s.spectra, y_name, f"Typical spectrum of all {s.n:,} pixels, with how much they vary",
                                 series[0][:2] if series else None)  # fmt: skip
    elif view == VIEWS[3]:
        fig = density_map_figure(
            s.axis,
            s.spectra,
            y_name,
            f"Where the values of all {s.n:,} pixels concentrate (brighter = more pixels)",
        )
    else:
        if len(series) < 2:
            st.info(
                "A difference needs two spectra: choose a second pixel or add one to the comparison workspace."
            )
            return
        d = np.asarray(series[0][1], float) - np.asarray(series[1][1], float)
        fig = spectrum_figure(s.axis, [(f"{series[0][0]} minus {series[1][0]}", d, {"color": "#6d4c9f"})],
                              f"Difference in {y_name.split(' (')[0].lower()}", "Difference spectrum (positive = first is higher)")  # fmt: skip
        fig.add_hline(y=0, line_dash="dot", line_color="#8a979a")
    fig.update_xaxes(range=[rng[1], rng[0]])
    if show_regions and view != VIEWS[3]:
        add_regions(fig, REGIONS)
    if show_peaks and series and s.value_kind == "absorbance" and view in (VIEWS[0], VIEWS[4]):
        y0 = np.asarray(series[0][1], float) if view == VIEWS[0] else d
        if np.isfinite(y0).all():
            noise = float(
                spectrum_metrics(np.asarray(series[0][1], float)[None], s.axis)["noise_quiet"][0]
            )
            pi, prom = peaks(y0, noise)
            fig.add_scatter(x=s.axis[pi], y=y0[pi], mode="markers", name=f"Detected peaks ({len(pi)})",
                            marker=dict(symbol="triangle-down", size=10, color="#4f7a28", line=dict(color="#2e4a17", width=1)),
                            customdata=prom, hovertemplate="%{x:,.1f} cm⁻¹<br>height %{y:.4f}<br>prominence %{customdata:.4f}<extra></extra>")  # fmt: skip
    st.plotly_chart(fig, width="stretch")
    st.caption("Values are drawn exactly as recorded. Peaks = local maxima with prominence ≥ max(5 × quiet-region noise, 2% of "
               "the curve's range) — an engineering rule, not lab-approved. Guide regions show where well-known bonds absorb.")  # fmt: skip

    if len(series) >= 2 and s.value_kind == "absorbance":
        r = compute("spectral_similarity", Scope("SPECTRUM", f"{series[0][0]} vs {series[1][0]}", s.source_description),
                    spectra=series[0][1], other=series[1][1])  # fmt: skip
        from components.explainable_metric import metric_card

        cc1, cc2 = st.columns([1, 2])
        metric_card(r, "1 = identical shape; not an identification", "#6d4c9f", where=cc1)
        diff = np.asarray(series[0][1], float) - np.asarray(series[1][1], float)
        if np.isfinite(diff).any():
            j = int(np.nanargmax(np.abs(np.nan_to_num(diff))))
            cc2.markdown(f'<div class="insight">📌 <b>What the data shows:</b> the largest difference between <b>{series[0][0]}</b> and '
                         f"<b>{series[1][0]}</b> is {diff[j]:+.4f} at {s.axis[j]:,.1f} cm⁻¹. <b>Alternative explanation:</b> thickness or "
                         "baseline offsets change intensity without any change in material. <b>Cannot be concluded:</b> that the two "
                         "pixels are different materials. <b>Next:</b> compare after background removal (Preprocessing sandbox).</div>",
                         unsafe_allow_html=True)  # fmt: skip

    if ctx.get("kind") == "pilot" and ctx.get("channel") == "absorbance" and sel:
        sids = s.meta.spectrum_id.iloc[sel].tolist()
        gold = L.load_gold_for(sids)
        with st.expander(
            "Original versus trial Gold (processed derivative, not laboratory-approved)"
        ):
            if gold.empty:
                st.info(
                    "No trial Gold result exists for these pixels (they were set aside or unusable)."
                )
            else:
                st.warning("Trial run C_asls_l2: asymmetric least squares background removal, then unit-length scaling. "
                           "Not approved by the laboratory; the measured spectrum above is unchanged.")  # fmt: skip
                gmap = dict(zip(gold.spectrum_id, gold.intensity, strict=True))
                g_series = [
                    (labels[i], gmap[sid]) for i, sid in zip(sel, sids, strict=True) if sid in gmap
                ]
                st.plotly_chart(
                    spectrum_figure(
                        s.axis, g_series, "Cleaned and scaled (no unit)", "Trial Gold spectra"
                    ),
                    width="stretch",
                )

    st.download_button("Download comparison (CSV with scope, identifiers and processing state)", export_csv(s, ctx, series, ids, rng),
                       file_name=f"{s.name.split(' ')[0]}_comparison.csv", mime="text/csv")  # fmt: skip
