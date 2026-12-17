"""Spectral anomaly investigator: three exploratory scores on the selected tile, linked to the pixel and copilot."""

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from components.charts import grid_from, heatmap_figure, spectrum_figure
from components.linked_selection import (
    get_context,
    go_to,
    on_map_select,
    select_pixel,
    update_context,
)
from components.metrics import provenance_badge
from components.research_copilot import ask
from components.theme import cards, intro, pixel_name
from intelligence import anomaly as A
from intelligence import calculation_engine as E

MATH = r"""
**Population.** All complete spectra (no missing points) of the selected tile: same instrument file, same 882-point axis
(validated). Spectra with missing values are listed as *not scored*. With *shape only*, each spectrum is first divided by
its Euclidean length so that overall intensity (thickness) does not dominate.

**1 · Robust spectral distance.** For each wavenumber $j$: median $m_j$ and scale $s_j = 1.4826\,\mathrm{MAD}_j$ over the tile.
$z_{ij} = (y_{ij}-m_j)/s_j$, score $= \sqrt{\tfrac{1}{p}\sum_j z_{ij}^2}$ (RMS robust z; ≈ 1 for a typical pixel).

**2 · PCA reconstruction error.** Fit the mean and the first $k$ principal components (SVD) on the *inlier* spectra
(robust distance ≤ 95th percentile, so a few strong outliers cannot define the components), reconstruct every spectrum;
score = RMS residual ÷ median RMS residual of the fitted spectra (1 = typical). High = shape not captured by the tile's
dominant patterns of variation.

**3 · Spatial neighbourhood deviation.** Reference = point-wise median of the measured neighbours in a $w\times w$ window
(edge pixels use fewer; < 3 complete neighbours → not scored); $z_{ij} = (y_{ij}-\mathrm{ref}_{ij})/s_j$; score = RMS of $z$.

**Flagging.** Robust z of the scores: $(\text{score}-\mathrm{median})/(1.4826\,\mathrm{MAD})$ > threshold. **Ranking:** score
descending, ties by pixel index. **Band contribution:** share of $\sum_j z_{ij}^2$ (or squared residual) inside each
wavenumber band.

These are exploratory measurements of *difference from the tile*, **not probabilities, not identifications and not evidence
of microplastics**. Parameters are engineering choices, not laboratory-approved.
"""


def results(s, ctx, k, size, thr, shape):
    tid = ctx.get("sha") or "upload:session"
    return {
        m: E.anomaly_for(s, tid, m, k=k, size=size, threshold=thr, shape_only=shape)
        for m in A.METHODS
    }


def render(s, ctx):
    st.header("Anomaly Investigation")
    intro("Which pixels of this tile differ most from the rest, and why? Three independent, documented scores are computed "
          "on the measured absorbance. Click a pixel on the map or a row in the table to inspect its evidence. Scores are "
          "exploratory: <b>not probabilities and not material identifications</b>.")  # fmt: skip
    provenance_badge(s)
    if s.value_kind != "absorbance" or not s.has_coordinates():
        st.info(
            "The anomaly investigator needs absorbance spectra with pixel coordinates. Choose 'Absorbance' under What to show."
        )
        return
    c = get_context()
    c1, c2, c3, c4, c5 = st.columns([1.4, 1, 0.8, 0.8, 0.9])
    method = c1.radio("Method shown on the map", list(A.METHODS), format_func=A.METHODS.get, key="an_method",
                      index=list(A.METHODS).index(c.anomaly_method))  # fmt: skip
    thr = c2.slider(
        "Flag when robust z of score >", 2.0, 8.0, float(c.anomaly_threshold), 0.5, key="an_thr"
    )
    k = c3.slider("PCA components k", 1, 15, int(c.anomaly_k), key="an_k")
    size = c4.radio("Neighbour window", [3, 5, 7], horizontal=False, key="an_size", format_func=lambda v: f"{v}×{v}",
                    index=[3, 5, 7].index(c.neighbourhood))  # fmt: skip
    shape = c5.toggle("Shape only (unit length)", value=False, key="an_shape")
    update_context(
        anomaly_method=method,
        anomaly_threshold=float(thr),
        anomaly_k=int(k),
        neighbourhood=int(size),
    )
    try:
        res = results(s, ctx, int(k), int(size), float(thr), bool(shape))
    except ValueError as e:
        st.warning(str(e))
        return
    R = res[method]
    rows, cols = int(s.meta.pixel_row.max()) + 1, int(s.meta.pixel_col.max()) + 1
    r_sel, c_sel = int(st.session_state.get("pix_row", 0)), int(st.session_state.get("pix_col", 0))
    left, right = st.columns([1.15, 1])
    left.plotly_chart(heatmap_figure(grid_from(s.meta, R.scores, rows, cols), f"{A.METHODS[method]} (score; 1 ≈ typical)", "score",
                                     highlight=(r_sel, c_sel), clickable=True, height=470), width="stretch",
                      key="an_map", on_select=lambda: on_map_select("an_map"), selection_mode="points")  # fmt: skip
    order = R.ranking()
    top = order[:25]
    tbl = pd.DataFrame({"Rank": np.arange(1, len(top) + 1), "Pixel": [pixel_name(s.meta.pixel_row[i], s.meta.pixel_col[i]) for i in top],
                        "Score": np.round(R.scores[top], 4), "Robust z": np.round(R.robust_z[top], 2),
                        "Flagged": ["yes" if R.flagged[i] else "no" for i in top]})  # fmt: skip
    with right:
        st.markdown(f"**{int(R.flagged.sum())} of {int(np.isfinite(R.scores).sum())} scored pixels flagged** "
                    f"(robust z > {thr:g}); {len(R.not_scored)} not scored. Top 25 (select a row to inspect):")  # fmt: skip
        ev = st.dataframe(
            tbl,
            hide_index=True,
            width="stretch",
            height=380,
            on_select="rerun",
            selection_mode="single-row",
            key="an_tbl",
        )
        if ev is not None and ev.selection.rows:
            j = int(top[ev.selection.rows[0]])
            st.button(f"Inspect {tbl.Pixel.iloc[ev.selection.rows[0]]}", on_click=select_pixel,
                      args=(int(s.meta.pixel_row[j]), int(s.meta.pixel_col[j])), key="an_pick")  # fmt: skip
    for n in R.notes[:3]:
        st.caption(n)

    i = E.pixel_index(s, r_sel, c_sel)
    st.subheader(f"Evidence for Row {r_sel} · Column {c_sel}")
    if i is None or not np.isfinite(R.scores[i]):
        st.info(
            "This pixel was not scored by this method (missing values, or too few complete neighbours)."
        )
        return
    rank = int(np.where(order == i)[0][0]) + 1
    cards([("Score", f"{R.scores[i]:.4f}", A.METHODS[method], "#6d4c9f"),
           ("Robust z of score", f"{R.robust_z[i]:.2f}", f"flag threshold {thr:g}", "#a8285a" if R.flagged[i] else "#5e6e72"),
           ("Rank in tile", f"{rank} of {len(order)}", "1 = most different", "#2a8c82"),
           ("Flagged", "yes" if R.flagged[i] else "no", "exploratory, not a probability", "#b7791f")])  # fmt: skip
    y = np.asarray(s.spectra[i], float)
    ref = R.reference[i]
    a, b = st.columns(2)
    ref_name = {
        "robust": "tile median",
        "pca": f"PCA reconstruction (k={int(k)})",
        "spatial": f"{size}×{size} neighbour median",
    }[method]
    if shape:
        y = y / np.linalg.norm(y)
    a.plotly_chart(spectrum_figure(s.axis, [(f"Reference: {ref_name}", ref, {"color": "#2a8c82", "width": 3}),
                                            (f"Row {r_sel} · Column {c_sel}", y, {"color": "#6d4c9f"})],
                                   "absorbance" + (" (unit length)" if shape else " (absorbance units)"), "Original versus reference"), width="stretch")  # fmt: skip
    dfig = spectrum_figure(
        s.axis,
        [("Pixel minus reference", y - ref, {"color": "#a8285a"})],
        "difference",
        "Spectral difference",
    )
    dfig.add_hline(y=0, line_dash="dot", line_color="#8a979a")
    b.plotly_chart(dfig, width="stretch")
    bands = A.band_contributions(R, i, s.axis)
    bc = pd.DataFrame(bands)
    fig = go.Figure(go.Bar(x=bc.share_pct, y=[f"{r.band_cm1} cm⁻¹ · {r.name}" for r in bc.itertuples()], orientation="h",
                           marker_color="#6d4c9f", text=[f"{v:.1f}%" for v in bc.share_pct], textposition="outside"))  # fmt: skip
    fig.update_layout(title="Which spectral regions contribute to the score (share of squared deviation)", height=360,
                      xaxis_title="share of the score's squared deviation (%)", yaxis=dict(autorange="reversed"))  # fmt: skip
    st.plotly_chart(fig, width="stretch")
    st.caption(
        "Band names are conventional infrared assignments for orientation only; a contribution is not evidence of a material."
    )

    st.markdown("**The three methods for this pixel**")
    cmp = A.compare_methods(res)
    rows_m = []
    for m, Rm in res.items():
        om = Rm.ranking()
        rk = int(np.where(om == i)[0][0]) + 1 if np.isfinite(Rm.scores[i]) else None
        rows_m.append({"Method": A.METHODS[m], "Score": round(float(Rm.scores[i]), 4) if rk else None,
                       "Robust z": round(float(Rm.robust_z[i]), 2) if rk else None, "Rank": rk, "Flagged": bool(Rm.flagged[i]),
                       "Pixels flagged in tile": int(Rm.flagged.sum())})  # fmt: skip
    st.dataframe(pd.DataFrame(rows_m), hide_index=True, width="stretch")
    st.caption("Agreement across the tile: " + "; ".join(f"{k_}: Spearman ρ = {v:.3f}, top-{cmp['top']} overlap {cmp['top_overlap'][k_]}"
                                                       for k_, v in cmp["spearman"].items()))  # fmt: skip
    q1, q2, q3 = st.columns(3)
    q1.button(
        "Why is this pixel unusual?",
        on_click=ask,
        args=("Why is this pixel unusual?",),
        key="an_q1",
        width="stretch",
    )
    q2.button(
        "Show the five most anomalous pixels",
        on_click=ask,
        args=("Show the five most anomalous pixels.",),
        key="an_q2",
        width="stretch",
    )
    q3.button(
        "Try preprocessing on this pixel",
        on_click=go_to,
        args=("preprocessing",),
        key="an_go",
        width="stretch",
    )
    with st.expander("How the scores are calculated"):
        st.markdown(MATH)
