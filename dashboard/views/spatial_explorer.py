"""Hyperspectral explorer: map → pixel → neighbourhood → region of interest, all on measured spectra."""

import numpy as np
import pandas as pd
import streamlit as st
from components.charts import (
    grid_from,
    heatmap_figure,
    row_waterfall_figure,
    spectrum_figure,
    spread_band_figure,
    surface_figure,
)
from components.evidence_panel import render_evidence
from components.linked_selection import add_comparison, get_context, on_map_select, update_context
from components.metrics import provenance_badge
from components.research_copilot import ask, tool_context
from components.theme import cards, intro, plain_flags
from copilot.tool_registry import run_tool
from data.spectral_adapter import mean_over, value_at
from intelligence import calculation_engine as E
from intelligence import hyperspectral as H
from intelligence.scientific_context import SpectrumRef

METRICS = ["Value at one wavenumber", "Average over a wavenumber range", "Highest value in each pixel",
           "Quality status with the active rules", "Pixels with a stored Silver flag"]  # fmt: skip
STATUS_CODE = {"ELIGIBLE": 0, "WARNING": 1, "EXCLUDED": 2, "INVALID": 3}
BAND = {"color": "#8a979a"}


def _map_values(s, ctx, metric, c2):
    lo, hi = float(s.axis.min()), float(s.axis.max())
    if metric == METRICS[0]:
        wn = c2.slider("Wavenumber (cm⁻¹)", lo, hi, 2915.0 if lo <= 2915 <= hi else (lo + hi) / 2, step=1.0, key="hx_wn",
                       help="2915 cm⁻¹ is where carbon–hydrogen bonds absorb strongly.")  # fmt: skip
        vals, used = value_at(s, wn)
        return vals, f"{s.y_label.split(' (')[0]} at {used:,.1f} cm⁻¹", "value"
    if metric == METRICS[1]:
        r = c2.slider(
            "Wavenumber range (cm⁻¹)",
            lo,
            hi,
            (2800.0, 3100.0) if lo <= 2800 else (lo, hi),
            key="hx_rng",
        )
        update_context(wn_range=(float(r[0]), float(r[1])))
        return (
            mean_over(s, *r),
            f"Average {s.y_label.split(' (')[0].lower()} from {r[0]:,.0f} to {r[1]:,.0f} cm⁻¹",
            "average",
        )
    if metric == METRICS[2]:
        with np.errstate(all="ignore"):
            return (
                np.nanmax(np.asarray(s.spectra, float), axis=1),
                f"Highest {s.y_label.split(' (')[0].lower()} in each pixel",
                "highest",
            )
    if metric == METRICS[3]:
        if s.value_kind != "absorbance":
            return (
                None,
                "Quality rules need absorbance. Choose 'Absorbance' under What to show.",
                "",
            )
        cfg = get_context().qc_config
        status = (
            E.classify_set(s, cfg)[0]
            if ctx.get("kind") == "upload"
            else E.tile_qc(ctx["sha"], cfg)[0]
        )
        return (
            np.array([STATUS_CODE[x] for x in status], float),
            "Quality status: 0 ready · 1 caution · 2 set aside · 3 unusable",
            "status",
        )
    if "qc_flags" not in s.meta:
        return None, "This data set has no stored quality flags.", ""
    return (
        (s.meta.qc_flags.map(len) > 0).astype(float).to_numpy(),
        "Pixels with a flag stored in Silver at ingestion (1 = flagged)",
        "flagged",
    )


def render(s, ctx):
    st.header("Hyperspectral Imaging")
    intro("Each square is one measured pixel of the 32 × 32 detector, placed by its recorded row and column. <b>Click</b> a "
          "pixel to inspect it; <b>drag a box</b> to define a region of interest (ROI). The pixel, its neighbourhood and the "
          "ROI are synchronised with the sidebar, the other pages and the Research Copilot. <b>This is a measurement map, "
          "not an outline of particles</b>; no physical size is shown because the pixel pitch is not verified.")  # fmt: skip
    provenance_badge(s)
    if not s.has_coordinates():
        st.info(
            "This data set has no recorded pixel positions, so no map is drawn (positions are never guessed from file order)."
        )
        return
    rows, cols = H.grid_shape(s)
    c1, c2, c3 = st.columns([1.2, 1.4, 0.9])
    metric = c1.selectbox("Colour each pixel by", METRICS, key="sp_metric")
    vals, title, cbar = _map_values(s, ctx, metric, c2)
    if vals is None:
        st.info(title)
        return
    style = c3.radio(
        "Map style", ["Flat map (click / box-select)", "3-D landscape"], key="sp_style"
    )
    for k, n in (("roi_rows", rows), ("roi_cols", cols)):  # keep ROI inside this tile's bounds
        lo_, hi_ = st.session_state.get(k, (0, min(7, n - 1)))
        st.session_state[k] = (max(0, min(int(lo_), n - 1)), max(0, min(int(hi_), n - 1)))
    rr, cc = st.session_state["roi_rows"], st.session_state["roi_cols"]
    roi_t = (int(rr[0]), int(rr[1]), int(cc[0]), int(cc[1]))
    update_context(roi=roi_t)
    grid = grid_from(s.meta, vals, rows, cols)
    r_sel, c_sel = int(st.session_state.get("pix_row", 0)), int(st.session_state.get("pix_col", 0))
    if style.startswith("Flat"):
        mode = st.radio(
            "Map interaction",
            ["Click to select a pixel", "Drag to draw a region of interest"],
            horizontal=True,
            key="hx_mode",
        )
        box = mode.startswith("Drag")
        st.plotly_chart(heatmap_figure(grid, title, cbar, highlight=(r_sel, c_sel), clickable=True, roi=roi_t, box_select=box),
                        width="stretch", key=f"sp_map_{'box' if box else 'pt'}", on_select=lambda: on_map_select(f"sp_map_{'box' if box else 'pt'}"),
                        selection_mode="box" if box else "points")  # fmt: skip
        st.caption("White square = selected pixel · dashed yellow box = region of interest.")
    else:
        st.plotly_chart(surface_figure(grid, title, cbar), width="stretch")
    finite = grid[np.isfinite(grid)]
    i = E.pixel_index(s, r_sel, c_sel)
    tid = ctx.get("sha") or (
        st.session_state["uploaded_record"].sample_id
        if st.session_state.get("uploaded_record")
        else "upload:session"
    )
    cards([("Selected pixel", f"Row {r_sel} · Column {c_sel}", "row 0 is at the top, as recorded", "#6d4c9f"),
           ("Value on this map", f"{grid[r_sel, c_sel]:.4f}" if np.isfinite(grid[r_sel, c_sel]) else "not measured",
            f"≥ {np.mean(finite <= grid[r_sel, c_sel]) * 100:.1f}% of pixels" if finite.size and np.isfinite(grid[r_sel, c_sel]) else "", "#3a9bc1"),
           ("Map range", f"{finite.min():.3f} – {finite.max():.3f}" if finite.size else "–", cbar, "#c8326b"),
           ("Unmeasured positions", f"{int(np.isnan(grid).sum())}", "shown as gaps, never filled", "#5e6e72")])  # fmt: skip
    if i is None:
        st.info("No spectrum was recorded at this pixel.")
        return
    tab_px, tab_nb, tab_roi = st.tabs(["Pixel", "Neighbourhood", "▭ Region of interest"])

    with tab_px:
        st.button(
            "Add this pixel to the comparison workspace",
            on_click=add_comparison,
            args=(SpectrumRef(tid, r_sel, c_sel),),
        )
        left, right = st.columns(2)
        left.plotly_chart(spread_band_figure(s.axis, s.spectra, s.y_label, f"Row {r_sel} · Column {c_sel} (dotted) against the whole tile",
                                             (f"Row {r_sel} · Column {c_sel}", s.spectra[i])), width="stretch")  # fmt: skip
        order = s.meta[s.meta.pixel_row == r_sel].sort_values("pixel_col")
        right.plotly_chart(row_waterfall_figure(s.axis, [(int(c), s.spectra[j]) for j, c in zip(order.index, order.pixel_col, strict=True)],
                                                f"Every spectrum along row {r_sel} (drag to rotate)", s.y_label.split(" (")[0]), width="stretch")  # fmt: skip
        if s.value_kind == "absorbance":
            render_evidence(run_tool("get_qc_flags", {}, tool_context()), "hx_flags")
        md = s.meta.iloc[i]
        flags = (
            plain_flags(md.qc_flags)
            if "qc_flags" in md and len(md.qc_flags)
            else ["No flags stored in Silver"]
        )
        st.dataframe(pd.DataFrame({"Detail": ["Pixel position", "Pixel number in the file", "Flags stored in Silver", "Instrument file", "Spectrum identifier"],
                                   "Value": [f"Row {r_sel} · Column {c_sel}", str(int(md.pixel_index)) if "pixel_index" in md else "–",
                                             "; ".join(flags), str(md.get("bronze_path", s.source_description)), str(md.get("spectrum_id", "–"))]}),
                     hide_index=True, width="stretch")  # fmt: skip

    with tab_nb:
        size = st.radio("Neighbourhood window", [3, 5, 7], horizontal=True, key="hx_nb", format_func=lambda k: f"{k} × {k}",
                        index=[3, 5, 7].index(get_context().neighbourhood))  # fmt: skip
        update_context(neighbourhood=int(size))
        nb, missing = H.neighbourhood(s, r_sel, c_sel, size)
        cmp = H.compare_to_group(s, i, nb)
        if not cmp["defined"]:
            st.info(
                "Not enough complete neighbouring spectra (or the selected spectrum has missing values)."
            )
        else:
            cards([("Neighbours used", f"{cmp['n_reference']}", f"{missing} positions outside the image or unmeasured", "#2a8c82"),
                   ("RMS difference from neighbour median", f"{cmp['rms_diff']:.4f}", s.y_label.split(" (")[0].lower() + " units", "#6d4c9f"),
                   ("Largest difference", f"{cmp['max_abs_diff']:+.4f}", f"at {cmp['max_at_cm1']:,.1f} cm⁻¹", "#c8326b"),
                   ("Shape similarity (cosine)", f"{cmp['cosine']:.4f}", "1 = identical shape; not an identification", "#3a9bc1")])  # fmt: skip
            a, b = st.columns(2)
            fig = spectrum_figure(s.axis, [("Neighbourhood 5th percentile", cmp["band_lo"], {"color": "#cdd5d3", "dash": "dot"}),
                                           ("Neighbourhood 95th percentile", cmp["band_hi"], {"color": "#cdd5d3", "dash": "dot"}),
                                           (f"Neighbour median ({cmp['n_reference']} pixels)", cmp["reference"], {"color": "#2a8c82", "width": 3}),
                                           (f"Row {r_sel} · Column {c_sel}", s.spectra[i], {"color": "#6d4c9f"})],
                                  s.y_label, f"Pixel against its {size} × {size} neighbourhood")  # fmt: skip
            a.plotly_chart(fig, width="stretch")
            d = spectrum_figure(
                s.axis,
                [("Pixel minus neighbour median", cmp["diff"], {"color": "#a8285a"})],
                "difference",
                "Difference spectrum",
            )
            d.add_hline(y=0, line_dash="dot", line_color="#8a979a")
            b.plotly_chart(d, width="stretch")
            st.button(
                "Ask: How does it differ from its neighbors?",
                on_click=ask,
                args=("How does this pixel differ from its neighbors?",),
                key="hx_ask_nb",
            )

    with tab_roi:
        st.caption(
            "Draw a box on the flat map, or set the bounds here (inclusive, recorded coordinates; clipped to the image)."
        )
        q1, q2 = st.columns(2)
        q1.slider("ROI rows", 0, rows - 1, key="roi_rows")
        q2.slider("ROI columns", 0, cols - 1, key="roi_cols")
        idx, roi, unmeasured = H.roi_indices(s, H.ROI(*roi_t))
        gs = H.group_stats(s, idx, get_context().qc_config)
        tile_all = H.group_stats(s, np.arange(s.n), get_context().qc_config)
        qc = gs.get("qc", {})
        cards([("Pixels in ROI", f"{gs['n_positions']}", f"{roi.label}; {unmeasured} unmeasured", "#b7791f"),
               ("Complete spectra", f"{gs['n_complete']}", f"{gs['n_with_missing']} with missing values (excluded from statistics)", "#2a8c82"),
               ("Mean value (ROI / tile)", f"{gs.get('mean_abs', float('nan')):.4f} / {tile_all.get('mean_abs', float('nan')):.4f}", s.y_label.split(" (")[0].lower(), "#6d4c9f"),
               ("Median point-wise spread (ROI / tile)", f"{gs.get('median_std', float('nan')):.4f} / {tile_all.get('median_std', float('nan')):.4f}", "standard deviation across pixels", "#3a9bc1")])  # fmt: skip
        if qc:
            n = max(sum(qc.values()), 1)
            st.markdown(f"**Quality in the ROI (active rules):** {qc['ELIGIBLE']} ready · {qc['WARNING']} caution "
                        f"({100 * qc['WARNING'] / n:.2f}%) · {qc['EXCLUDED']} set aside · {qc['INVALID']} unusable, of {n}.")  # fmt: skip
        if "mean" in gs:
            series = [("ROI mean − 1 SD", gs["mean"] - gs["std"], {"color": "#fde68a", "dash": "dot"}),
                      ("ROI mean + 1 SD", gs["mean"] + gs["std"], {"color": "#fde68a", "dash": "dot"}),
                      (f"ROI mean ({gs['n_complete']} spectra)", gs["mean"], {"color": "#b7791f", "width": 3}),
                      ("ROI median", gs["median"], {"color": "#8a5c12", "dash": "dash"}),
                      (f"Whole-tile mean ({tile_all['n_complete']} spectra)", tile_all["mean"], {"color": "#33474c", "width": 2}),
                      (f"Selected pixel Row {r_sel} · Column {c_sel}", s.spectra[i], {"color": "#6d4c9f"})]  # fmt: skip
            st.plotly_chart(
                spectrum_figure(
                    s.axis,
                    series,
                    s.y_label,
                    "Region of interest against the whole tile and the selected pixel",
                ),
                width="stretch",
            )
        st.button(
            "Ask: Compare this ROI against the entire tile",
            on_click=ask,
            args=("Compare this ROI against the entire tile.",),
            key="hx_ask_roi",
        )
