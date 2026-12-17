"""Spectral Similarity: find the particle spectra most similar to a query spectrum.

Exploratory search. Similarity scores are not probabilities, and neighbours' labels are classifier predictions,
so a set of similar spectra is a research lead, never an identification.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from components import ui
from components.theme import INDIGO_2, POLYMER_COLORS, TEAL, WAVENUMBER_AXIS, cards, page_header
from data import particle_loader as P
from data import similarity as S
from views.particle_explorer import K_LOC, K_PART, K_REG, K_SAMP, open_particle

from ftir_platform.gavin import rules as R
from ftir_platform.identification.similarity_index import IndexConfig

EVAL = Path(__file__).resolve().parents[2] / "reports/similarity/nn_label_agreement.json"
METHODS = {"Pearson correlation": "pearson", "Cosine similarity": "cosine", "Spectral angle": "sam"}
SOURCES = ("Particle (Particle Explorer selection)", "Selected pixel or uploaded spectrum")


def find_similar_to_particle(location, sample, region, particle_id) -> None:
    """Callback: run a similarity search for one particle (usable from any page)."""
    st.session_state[K_LOC], st.session_state[K_SAMP] = location, sample
    st.session_state[K_REG], st.session_state[K_PART] = int(region), int(particle_id)
    st.session_state["sim_source"] = SOURCES[0]
    st.session_state["page"] = "Spectral Similarity"


@st.cache_resource(show_spinner="Building the spectral similarity index (first use only)...")
def _index(derivative: bool):
    return S.load_or_build(IndexConfig(derivative=derivative))


def _eval_report() -> dict:
    try:
        return json.loads(EVAL.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def _scaled(y: np.ndarray) -> np.ndarray:
    r = float(np.ptp(y)) or 1.0
    return (y - float(np.min(y))) / r


def render(s, ctx):
    page_header("Spectral Similarity", "Scientific Analysis")
    if not P.available():
        st.info("The particle analysis dataset is not loaded, so there are no spectra to search.")
        return
    st.session_state.setdefault("sim_source", SOURCES[0])
    c1, c2, c3, c4 = st.columns([1.5, 1.1, 1.1, 0.8])
    source = c1.radio("Query spectrum", SOURCES, key="sim_source")
    method_label = c2.selectbox("Similarity measure", list(METHODS), key="sim_method")
    form = c3.selectbox("Spectral form", ["First derivative", "Absorbance"], key="sim_form",
                        help="The first derivative (Savitzky–Golay, 9 points) removes offsets and sloping baselines.")  # fmt: skip
    k = int(c4.number_input("Neighbours", 5, 200, 25, step=5, key="sim_k"))
    f1, f2, f3 = st.columns(3)
    only_identified = f1.toggle("Only identified microplastics", value=True, key="sim_only_id")
    other_sample = f2.toggle("Exclude the query's own sample", value=False, key="sim_other_sample",
                             help="Fragments of one particle can sit in the same sample; excluding it gives a stricter search.")  # fmt: skip
    locs = sorted(P.particles()["location"].unique())
    loc_filter = f3.multiselect(
        "Restrict to locations", locs, key="sim_locs", format_func=lambda x: x.replace("_", " ")
    )

    method = METHODS[method_label]
    idx, meta, stats = _index(form == "First derivative")
    cfg = idx.cfg
    q_row, q_vec, q_label, q_sample, q_title, q_xy = None, None, None, None, "", None
    if source == SOURCES[0]:
        loc, samp, reg, pid = (st.session_state.get(K) for K in (K_LOC, K_SAMP, K_REG, K_PART))
        if None in (loc, samp, reg, pid):
            d = P.particles()
            r0 = d[R.likely_microplastic_mask(d)].iloc[0]
            loc, samp, reg, pid = (
                r0["location"],
                r0["sample"],
                int(r0["region"]),
                int(r0["particle_id"]),
            )
        q_row, q_vec = S.query_from_particle(meta, idx, loc, samp, reg, pid)
        rec = P.particle(loc, samp, reg, pid)
        q_label = rec["polymer"] if rec is not None and isinstance(rec["polymer"], str) else None
        q_sample = samp
        q_title = f"Particle {P.passport_id(samp, reg, pid)}" + (f" ({q_label})" if q_label else "")
        q_xy = P.spectrum(loc, samp, int(reg), int(pid))
        if q_vec is None:
            st.info("This particle has no stored spectrum, so it cannot be searched. Choose another particle in "
                    "Particle Explorer.")  # fmt: skip
            return
    else:
        q_xy, q_title = _pixel_query(s)
        if q_xy is None:
            st.info("Select a pixel in Spectral Explorer or Hyperspectral Imaging, or load a spectrum in Sample "
                    "Management, then return here.")  # fmt: skip
            return
        q_vec = S.query_from_spectrum(q_xy[0], q_xy[1], cfg)
        if q_vec is None:
            st.info(
                f"This spectrum does not cover {cfg.axis()[0]:.0f}–{cfg.axis()[-1]:.0f} cm⁻¹, so it cannot be compared."
            )
            return

    exclude = np.zeros(len(meta), dtype=bool)
    if q_row is not None:
        exclude[q_row] = True
    if only_identified:
        exclude |= ~R.likely_microplastic_mask(
            meta.assign(quality_available=meta["spectral_quality"].notna())
        ).to_numpy()
    exclude |= meta["failed"].astype(bool).to_numpy()
    if other_sample and q_sample:
        exclude |= (meta["sample"] == q_sample).to_numpy()
    if loc_filter:
        exclude |= ~meta["location"].isin(loc_filter).to_numpy()
    top, scores = idx.top(q_vec, method, k, exclude=exclude)
    if not len(top):
        st.info("No spectra match these settings.")
        return
    res = meta.iloc[top].copy()
    res["score"] = scores[top]
    if method == "sam":
        res["score"] = np.degrees(res["score"])
    res["passport"] = [
        P.passport_id(a, b, c)
        for a, b, c in zip(res["sample"], res["region"], res["particle_id"], strict=True)
    ]

    st.markdown(f"**Query:** {q_title}")
    unit = "°" if method == "sam" else ""
    agree = (res["polymer"] == q_label).mean() * 100 if q_label else None
    cards([("Most similar", f"{res['score'].iloc[0]:.3f}{unit}", method_label.lower() + (" (lower is closer)" if method == "sam" else ""), TEAL),
           (f"Median of top {len(res)}", f"{res['score'].median():.3f}{unit}", "same measure", INDIGO_2),
           ("Same label as query", f"{agree:.0f}%" if agree is not None else "n/a",
            f"of the {len(res)} neighbours share '{q_label}'" if q_label else "query has no polymer label", "#0f766e"),
           ("Locations represented", f"{res['location'].nunique()}", f"{res['sample'].nunique()} samples", "#d97706")])  # fmt: skip

    left, right = st.columns([1.7, 1])
    with left:
        _overlay(q_xy, q_title, res.head(6))
    with right:
        comp = res["polymer"].fillna("Unclassified").value_counts()
        order = [p for p in R.sort_polymers(comp.index) if p in comp.index][::-1]
        fig = go.Figure(go.Bar(y=order, x=[int(comp[p]) for p in order], orientation="h",
                               marker_color=[POLYMER_COLORS.get(p, "#94a3b8") for p in order]))  # fmt: skip
        fig.update_layout(height=380, title=f"Labels among the {len(res)} neighbours<br><sup>classifier predictions, not an identification</sup>",
                          xaxis_title="spectra", margin=dict(l=8, r=8, t=56, b=40))  # fmt: skip
        st.plotly_chart(fig, width="stretch")

    show = res[
        ["passport", "location", "polymer", "polymer_confidence", "spectral_quality", "score"]
    ].reset_index(drop=True)
    cc = st.column_config
    ev = st.dataframe(show, hide_index=True, width="stretch", height=360, on_select="rerun", selection_mode="single-row",
                      key="sim_table",
                      column_config={"passport": "Particle", "location": "Location", "polymer": "Label",
                                     "polymer_confidence": cc.NumberColumn("Match confidence", format="%.3f"),
                                     "spectral_quality": cc.NumberColumn("Spectral quality", format="%.3f"),
                                     "score": cc.NumberColumn(method_label + (" (°)" if method == "sam" else ""), format="%.4f")})  # fmt: skip
    rows = ev.selection.rows if ev is not None and hasattr(ev, "selection") else []
    if rows:
        r = res.iloc[rows[0]]
        st.button(f"Open particle passport: {r['passport']}", type="primary", key="sim_open",
                  on_click=open_particle, args=(r["location"], r["sample"], int(r["region"]), int(r["particle_id"])))  # fmt: skip
    elif not ui.is_presentation():
        st.caption("Select a row to open that particle's passport.")
    st.download_button(
        "Download results (CSV)",
        show.to_csv(index=False),
        "similar_spectra.csv",
        "text/csv",
        key="sim_dl",
    )
    _method_notes(cfg, stats)


def _pixel_query(s):
    if s is None:
        return None, ""
    from components.linked_selection import get_context
    from intelligence import calculation_engine as E

    c = get_context()
    if c.pixel_row is None or c.pixel_col is None or s.value_kind != "absorbance":
        return None, ""
    i = E.pixel_index(s, c.pixel_row, c.pixel_col)
    if i is None:
        return None, ""
    return (
        s.axis,
        np.asarray(s.spectra[i], dtype=float),
    ), f"Pixel row {c.pixel_row}, column {c.pixel_col} of {s.name}"


def _overlay(q_xy, q_title, nb: pd.DataFrame) -> None:
    fig = go.Figure()
    if q_xy is not None:
        fig.add_trace(go.Scatter(x=q_xy[0], y=_scaled(np.asarray(q_xy[1], float)), mode="lines", name="Query",
                                 line=dict(color="#0b1728", width=2.4)))  # fmt: skip
    for r in nb.itertuples():
        sp = P.spectrum(r.location, r.sample, int(r.region), int(r.particle_id))
        if sp is None:
            continue
        fig.add_trace(go.Scatter(x=sp[0], y=_scaled(sp[1]), mode="lines", opacity=0.75,
                                 name=f"{r.passport} · {r.polymer} · {r.score:.3f}",
                                 line=dict(color=POLYMER_COLORS.get(r.polymer, "#94a3b8"), width=1.2)))  # fmt: skip
    fig.update_xaxes(autorange="reversed", title=WAVENUMBER_AXIS)
    fig.update_layout(height=470, title="Query and the closest spectra<br><sup>each scaled to 0–1 to compare shape</sup>",
                      yaxis_title="scaled absorbance", legend=dict(font=dict(size=10), orientation="h", y=-0.28, x=0),
                      margin=dict(l=48, r=8, t=56, b=40))  # fmt: skip
    st.plotly_chart(fig, width="stretch")


def _method_notes(cfg: IndexConfig, stats: dict) -> None:
    if ui.is_presentation():
        return
    with st.expander("Method and evaluation"):
        ax = cfg.axis()
        st.markdown(
            f"- **Index:** {stats.get('indexed', 0):,} particle spectra, linearly resampled to a common grid of "
            f"{ax[0]:.0f}–{ax[-1]:.0f} cm⁻¹ every {cfg.step_cm1:g} cm⁻¹; "
            + ", ".join(f"{lo:.0f}–{hi:.0f} cm⁻¹" for lo, hi in cfg.mask_ranges)
            + " excluded (atmospheric CO₂).\n"
            "- **Pearson correlation** compares shape after removing each spectrum's mean; **cosine similarity** "
            "compares direction without centring; **spectral angle** is arccos(cosine), so it ranks exactly like cosine.\n"
            "- Scores are not probabilities. Neighbour labels are classifier predictions; agreement is a research "
            "lead, not an identification.\n"
            "- Pixel and uploaded spectra are raw absorbance, while particle spectra are background-subtracted, so "
            "cross-type comparisons are approximate."
        )  # fmt: skip
        rep = _eval_report()
        if rep:
            rows = [{"Setting": k.replace(":", " · ").replace("_", " "),
                     "Nearest neighbour has the same label (any other particle)": v["top1_agreement_any_other"],
                     "Same label (neighbour from a different sample)": v["top1_agreement_other_sample"]}
                    for k, v in rep["results"].items()]  # fmt: skip
            st.markdown(f"**Evaluation** on {next(iter(rep['setup'].values()))['queries']:,} identified microplastics "
                        "(seeded random sample, leave-one-out):")  # fmt: skip
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                         column_config={c: st.column_config.NumberColumn(format="percent") for c in rows[0] if c != "Setting"})  # fmt: skip
            chance = next(iter(rep["setup"].values())).get("chance_agreement")
            st.caption(rep.get("caveat", "") + (" Chance level (two random identified microplastics share a "
                                                 f"label): {chance:.0%}." if chance else ""))  # fmt: skip
