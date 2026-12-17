import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from components.charts import preprocessing_panels, spectrum_figure
from components.explainable_metric import metric_card
from components.linked_selection import get_context, update_context
from components.metrics import provenance_badge
from components.research_copilot import ask
from components.theme import intro, pixel_name
from data import local_loader as L
from intelligence import calculation_engine as E
from intelligence import preprocessing_sandbox as P
from intelligence.metric_registry import Scope, compute

from ftir_platform.gold.baseline import asls, rubberband
from ftir_platform.gold.normalization import normalize
from ftir_platform.gold.preprocessing import peaks

LABEL = "Exploratory preprocessing, not laboratory-approved Gold output."
BASELINES = {"Asymmetric least squares (hugs the bottom of the curve)": "AsLS",
             "Rubber band (stretched under the curve)": "Rubber-band", "No background removal": "None"}  # fmt: skip
SCALINGS = {"Scale to unit length (compare shapes)": "L2", "Standard normal variate (average 0, spread 1)": "SNV",
            "No scaling": "None"}  # fmt: skip


def preview(y, axis, baseline: str, lam: float, p: float, norm: str):
    """Pure function: returns (baseline, corrected, normalized, ok). Input is copied, never modified."""
    y = np.array(y, dtype=np.float64, copy=True)
    if baseline == "AsLS":
        b = asls(y, lam=lam, p=p)
    elif baseline == "Rubber-band":
        b = rubberband(y, axis)
    else:
        b = np.zeros_like(y)
    z = y - b
    zn, _, ok = normalize(z[None], {"None": "none", "L2": "l2", "SNV": "snv"}[norm])
    return b, z, zn[0], bool(ok[0])


def peak_sets(raw, processed, noise: float, tol: int = 2) -> dict:
    """Indices of peaks kept / lost / newly appearing after processing (same rule as the project's checks)."""
    ri, _ = peaks(raw, noise)
    scale = np.ptp(processed) / np.ptp(raw) if np.ptp(raw) > 0 else 1.0
    pi, _ = peaks(processed, noise * abs(scale))
    kept, lost, used = [], [], set()
    for a in ri:
        j = int(np.argmin(np.abs(pi - a))) if len(pi) else -1
        if j >= 0 and abs(pi[j] - a) <= tol and j not in used:
            used.add(j)
            kept.append(int(a))
        else:
            lost.append(int(a))
    return {
        "kept": kept,
        "lost": lost,
        "new": [int(pi[j]) for j in range(len(pi)) if j not in used],
    }


BASE_CODES = {"AsLS": "asls", "Rubber-band": "rubberband", "None": "none"}
NORM_CODES = {"L2": "l2", "SNV": "snv", "None": "none"}


def _config_controls(col, tag: str, defaults: dict):
    col.markdown(f"**Configuration {tag}**")
    b = col.selectbox(
        "Background removal",
        list(BASELINES),
        key=f"pp_{tag}_b",
        index=list(BASELINES.values()).index(defaults["baseline"]),
    )
    lam = col.select_slider("AsLS smoothness λ", [1e4, 1e5, 1e6, 1e7, 1e8], value=defaults["lam"], key=f"pp_{tag}_lam",
                            format_func=lambda v: f"{v:,.0f}", disabled=BASELINES[b] != "AsLS")  # fmt: skip
    pa = col.select_slider("AsLS asymmetry p", [0.0005, 0.001, 0.005, 0.01, 0.05], value=defaults["p"], key=f"pp_{tag}_p",
                           disabled=BASELINES[b] != "AsLS")  # fmt: skip
    sm = col.toggle(
        "Savitzky–Golay smoothing", value=defaults["smoothing"] == "savgol", key=f"pp_{tag}_sg"
    )
    w = col.select_slider(
        "Window (points, odd)",
        [5, 7, 9, 11, 13, 15, 17, 21, 25, 31, 41],
        value=defaults["window"],
        key=f"pp_{tag}_w",
        disabled=not sm,
    )
    po = col.select_slider(
        "Polynomial order",
        [1, 2, 3, 4, 5],
        value=defaults["polyorder"],
        key=f"pp_{tag}_po",
        disabled=not sm,
    )
    n = col.selectbox(
        "Scaling",
        list(SCALINGS),
        key=f"pp_{tag}_n",
        index=list(SCALINGS.values()).index(defaults["normalization"]),
    )
    try:
        cfg = P.make_config(
            f"{tag}",
            BASE_CODES[BASELINES[b]],
            lam,
            pa,
            "savgol" if sm else "none",
            w,
            po,
            NORM_CODES[SCALINGS[n]],
        )
    except ValueError as e:
        col.error(f"Invalid combination: {e}")
        return None, None
    col.caption(f"config id `{cfg.config_id}`")
    return cfg, {"baseline": BASELINES[b], "lam": lam, "p": pa, "normalization": SCALINGS[n], "smoothing": "savgol" if sm else "none",
                 "window": w, "polyorder": po}  # fmt: skip


@st.cache_data(show_spinner=False)
def _sensitivity(tile_id: str, _spectra, axis_key: int, thresholds: tuple):
    return P.threshold_sensitivity(_spectra, np.linspace(*L.SILVER_AXIS[:2], axis_key), thresholds)


def render(s, ctx):
    st.header("Preprocessing Laboratory")
    intro("Try background removal, Savitzky–Golay smoothing and scaling on the selected pixel with the project's own Phase 4 "
          "algorithms, compare two configurations side by side, and see which peaks survive. The measured spectrum is never "
          "changed and nothing is saved unless you export it.")  # fmt: skip
    provenance_badge(s)
    st.error(P.EXPERIMENTAL, icon="🧪")
    st.markdown('<div class="insight"><b>Approval status:</b> no preprocessing is laboratory-approved. The stored trial Gold '
                "pilot used <b>C_asls_l2</b> (config id 425dbee2f7294d6f: AsLS λ = 1,000,000, p = 0.001, no smoothing, unit "
                "length). Lab questions Q1 (water band) and Q2 (filter edge) decide the method.</div>", unsafe_allow_html=True)  # fmt: skip
    if s.value_kind != "absorbance":
        st.info(
            "Preprocessing is only offered for absorbance. Choose 'Absorbance' under *What to show*."
        )
        return
    from views.spectral_explorer import spectrum_labels

    labels = spectrum_labels(s)
    c = get_context()
    cur = (
        pixel_name(c.pixel_row, c.pixel_col)
        if c.pixel_row is not None and s.has_coordinates()
        else labels[len(labels) // 2]
    )
    i = labels.index(st.selectbox("Pixel (defaults to the selected pixel)", labels, index=labels.index(cur) if cur in labels else 0,
                                  key=f"pp_pix_{cur}"))  # fmt: skip
    y = np.asarray(s.spectra[i], dtype=np.float64)
    if not np.isfinite(y).all():
        st.warning("This pixel contains missing values, so preprocessing isn't applied.")
        return
    ca, cb = st.columns(2)
    cfg_a, proc_a = _config_controls(ca, "A", {**c.processing})
    cfg_b, _ = _config_controls(cb, "B", {"baseline": "Rubber-band", "lam": 1e6, "p": 0.001, "smoothing": "savgol", "window": 11,
                                          "polyorder": 3, "normalization": "L2"})  # fmt: skip
    if cfg_a is None or cfg_b is None:
        return
    update_context(processing=proc_a)
    ra, rb = P.run(y, s.axis, cfg_a), P.run(y, s.axis, cfg_b)
    sets = peak_sets(y, ra.final, ra.noise)
    st.plotly_chart(preprocessing_panels(s.axis, y, ra.baseline, ra.corrected, ra.final, sets, "absorbance (absorbance units)",
                                         f"Configuration A final ({cfg_a.normalization.method})"), width="stretch")  # fmt: skip
    o1, o2 = st.columns(2)
    o1.plotly_chart(spectrum_figure(s.axis, [("Measured", y, {"color": "#33474c", "width": 2}),
                                             ("A (rescaled to measured range)", ra.scaled_for_comparison, {"color": "#6d4c9f"}),
                                             ("B (rescaled to measured range)", rb.scaled_for_comparison, {"color": "#2a8c82", "dash": "dash"})],
                                    "absorbance (absorbance units)", "Measured versus processed (shape comparison)"), width="stretch")  # fmt: skip
    dfig = spectrum_figure(s.axis, [("A − measured", ra.scaled_for_comparison - y, {"color": "#6d4c9f"}),
                                    ("B − measured", rb.scaled_for_comparison - y, {"color": "#2a8c82", "dash": "dash"})],
                           "difference (absorbance units)", "Difference spectra (processed rescaled minus measured)")  # fmt: skip
    dfig.add_hline(y=0, line_dash="dot", line_color="#8a979a")
    o2.plotly_chart(dfig, width="stretch")
    st.caption("Processed curves are linearly rescaled to the measured spectrum's range only for overlay; the rescaling does not "
               "change peak positions or relative heights.")  # fmt: skip

    metric = st.selectbox(
        "Rank configurations by",
        list(P.RANK_METRICS),
        format_func=lambda m: P.RANK_METRICS[m][0],
        key="pp_rank",
    )
    trial = P.make_config("Trial Gold C_asls_l2", "asls", 1e6, 0.001, "none", 7, 2, "l2")
    comp = P.compare_configs(y, s.axis, [cfg_a, cfg_b, trial], metric)
    st.dataframe(pd.DataFrame(comp), hide_index=True, width="stretch")
    st.caption("A peak counts if its prominence ≥ max(5 × quiet-region noise, 2% of the range); 'clear' = twice that; "
               "matched within ±2 points (±6.3 cm⁻¹, below the 8 cm⁻¹ resolution). Ranking ties are broken by config id.")  # fmt: skip
    pr = compute("peak_preservation", Scope("SPECTRUM", f"{labels[i]} of {E.tile_scope(ctx['sha']).label if ctx.get('kind') == 'pilot' else 'uploaded file'}",
                                            s.source_description), spectra=y, axis=s.axis, processed=ra.final)  # fmt: skip
    pc1, pc2 = st.columns([1, 2])
    metric_card(pr, "configuration A, live", "#4f7a28", where=pc1)
    with pc2.expander(
        "Peak positions and relative heights, measured vs configuration A", expanded=False
    ):
        st.dataframe(
            pd.DataFrame(P.peak_table(ra, s.axis)).round(4),
            hide_index=True,
            width="stretch",
            height=300,
        )
    q1, q2, q3 = st.columns(3)
    q1.button(
        "What changed after baseline correction?",
        on_click=ask,
        args=("What changed after baseline correction?",),
        key="pp_q1",
        width="stretch",
    )
    q2.button(
        "Did smoothing alter important peaks?",
        on_click=ask,
        args=("Did smoothing alter important peaks?",),
        key="pp_q2",
        width="stretch",
    )
    q3.button("Which configuration preserves peaks better?", on_click=ask,
              args=("Which preprocessing configuration preserves peaks better?",), key="pp_q3", width="stretch")  # fmt: skip

    st.subheader("Quality-threshold sensitivity (this tile)")
    ths = tuple(np.round(np.arange(1.5, 4.01, 0.25), 2))
    sens = (
        P.threshold_sensitivity(s.spectra, s.axis, ths)
        if ctx.get("kind") != "pilot"
        else _sensitivity(ctx["sha"], s.spectra, s.axis.size, ths)
    )
    sd = pd.DataFrame(sens)
    fig = go.Figure()
    for col_, colour in (
        ("ELIGIBLE", "#4f7a28"),
        ("WARNING", "#c98a1b"),
        ("EXCLUDED", "#c26a2b"),
        ("INVALID", "#b42318"),
    ):
        fig.add_scatter(
            x=sd.high_ab_threshold,
            y=sd[col_],
            name=col_.capitalize(),
            mode="lines+markers",
            line=dict(color=colour),
        )
    fig.add_vline(x=c.high_ab, line_dash="dot", annotation_text=f"active {c.high_ab:g}")
    fig.update_layout(title="Spectra per QC status as the high-absorbance threshold changes", xaxis_title="threshold (absorbance units)",
                      yaxis_title="spectra in this tile", height=360)  # fmt: skip
    st.plotly_chart(fig, width="stretch")
    st.button("How many spectra would this QC threshold exclude?", on_click=ask,
              args=("How many spectra would this QC threshold exclude?",), key="pp_q4")  # fmt: skip

    lineage = {"spectrum_id": str(s.meta.spectrum_id.iloc[i]) if "spectrum_id" in s.meta else None, "pixel": labels[i],
               "tile_sha256": ctx.get("sha"), "source": s.source_description, "provenance": s.provenance_label}  # fmt: skip
    st.download_button("Export configuration A result (JSON: parameters, config id, lineage, peaks, comparison)",
                       P.export_document(ra, s.axis, lineage, comp).encode(), file_name=f"sandbox_{cfg_a.config_id}.json",
                       mime="application/json")  # fmt: skip
    if ctx.get("kind") == "pilot":
        gold = L.load_gold_for([s.meta.spectrum_id.iloc[i]])
        if not gold.empty:
            with st.expander("Compare with the saved trial Gold result"):
                st.plotly_chart(spectrum_figure(s.axis, [("Saved trial-run result", gold.intensity.iloc[0], {"color": "#2a8c82"}),
                                                         ("Configuration A (live)", ra.final, {"color": "#6d4c9f", "dash": "dot"})],
                                                "no unit (scaled)", "Saved trial run versus configuration A"), width="stretch")  # fmt: skip
