"""Particle Explorer: drill down location > sample > region > particle, and open a particle's passport.

Every value shown is read from the particle analysis dataset (measured, derived or predicted, and labelled as
such). Reviews are stored separately (components.workspace_store) and never change the records.
"""

from __future__ import annotations

import base64
import json

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from components import particle_filters as PF
from components import ui
from components import workspace_store as W
from components.theme import (
    INDIGO_2,
    MUTED,
    POLYMER_COLORS,
    TEAL,
    WAVENUMBER_AXIS,
    badge,
    cards,
    page_header,
)
from data import particle_loader as P

from ftir_platform.gavin import rules as R

K_LOC, K_SAMP, K_REG, K_PART, K_MAP = (
    "px_location",
    "px_sample",
    "px_region",
    "px_particle",
    "px_map",
)
STATUS_COLOURS = {"Not reviewed": "#94a3b8", "Confirmed": "#15803d", "Disputed": "#b91c1c",
                  "Needs re-measurement": "#b45309"}  # fmt: skip


# ----------------------------------------------------------------------------- navigation state
def open_particle(location: str, sample: str, region: int, particle_id: int) -> None:
    """Callback: point the explorer at one particle (usable from any page)."""
    st.session_state[K_LOC], st.session_state[K_SAMP] = location, sample
    st.session_state[K_REG], st.session_state[K_PART] = int(region), int(particle_id)
    st.session_state["page"] = "Particle Explorer"


def _on_map_select() -> None:
    ev = st.session_state.get(K_MAP)
    try:
        pts = ev["selection"]["points"]
    except (KeyError, TypeError):
        return
    for pt in pts or []:
        pid = _first_scalar(pt.get("customdata"))
        if pid is not None:  # the selection ring has no customdata and is skipped
            st.session_state[K_PART] = pid
            return


def _first_scalar(cd) -> int | None:
    """Plotly sends customdata as a scalar, a list or a {"0": value} mapping depending on the trace."""
    while isinstance(cd, dict | list | tuple):
        if not cd:
            return None
        cd = next(iter(cd.values())) if isinstance(cd, dict) else cd[0]
    try:
        return int(cd)
    except (TypeError, ValueError):
        return None


def _on_search() -> None:
    hit = P.find_by_passport_id(st.session_state.get("px_search", ""))
    if hit is not None:
        open_particle(hit["location"], hit["sample"], int(hit["region"]), int(hit["particle_id"]))
        st.session_state["px_search_msg"] = ""
    else:
        st.session_state["px_search_msg"] = "No particle with that identifier."


def _valid(key: str, options: list, default_index: int = 0) -> None:
    if not options:
        return
    if st.session_state.get(key) not in options:
        st.session_state[key] = options[min(default_index, len(options) - 1)]


# ----------------------------------------------------------------------------- images
@st.cache_data(show_spinner=False, max_entries=64)
def _img_uri(path: str) -> tuple[str, int, int]:
    from PIL import Image

    with Image.open(path) as im:
        w, h = im.size
    with open(path, "rb") as f:
        return "data:image/jpeg;base64," + base64.b64encode(f.read()).decode(), w, h


@st.cache_data(show_spinner=False, max_entries=256)
def _crop(path: str, fx: float, fy: float, half: int = 64, zoom: int = 3):
    """Square crop around a centroid (fractions of the image), enlarged for display."""
    from PIL import Image

    with Image.open(path) as im:
        w, h = im.size
        cx, cy = fx * w, fy * h
        box = (
            int(max(cx - half, 0)),
            int(max(cy - half, 0)),
            int(min(cx + half, w)),
            int(min(cy + half, h)),
        )
        c = im.crop(box).convert("RGB")
        return c.resize((c.width * zoom, c.height * zoom), Image.Resampling.LANCZOS)


# ----------------------------------------------------------------------------- page
def render(s, ctx):
    page_header("Particle Explorer", "Research Intelligence")
    if not P.available():
        PF.unavailable_notice()
        return
    d = P.particles()
    st.text_input("Find a particle by identifier", key="px_search", on_change=_on_search,
                  placeholder="e.g. 260407_Bilanhlolo_at_Blue_Lagoon1-R01-P0003")  # fmt: skip
    if msg := st.session_state.get("px_search_msg"):
        st.caption(msg)

    locs = sorted(d["location"].unique())
    _valid(K_LOC, locs)
    c1, c2, c3, c4 = st.columns([1.2, 1.4, 0.7, 0.9])
    loc = c1.selectbox("Location", locs, key=K_LOC, format_func=lambda x: x.replace("_", " "))
    dl = d[d["location"] == loc]
    samples = sorted(dl["sample"].unique())
    _valid(K_SAMP, samples)
    samp = c2.selectbox("Sample", samples, key=K_SAMP)
    ds = dl[dl["sample"] == samp]
    regions = sorted(int(r) for r in ds["region"].unique())
    _valid(K_REG, regions)
    reg = c3.selectbox("Region", regions, key=K_REG)
    dr = ds[ds["region"] == reg].sort_values("particle_id")
    pids = [int(p) for p in dr["particle_id"]]
    _valid(K_PART, pids)
    lab = {int(r.particle_id): f"#{int(r.particle_id)} · {r.polymer if isinstance(r.polymer, str) else 'unclassified'}"
           for r in dr.itertuples()}  # fmt: skip
    pid = c4.selectbox("Particle", pids, key=K_PART, format_func=lambda p: lab.get(p, str(p)))

    _level_summary(loc, dl, samp, ds, reg, dr)
    left, right = st.columns([1.05, 1])
    with left:
        _region_map(loc, samp, reg, dr, pid)
    with right:
        row = P.particle(loc, samp, reg, pid)
        if row is None:
            st.info("This particle is not in the dataset.")
            return
        _passport_header(row)
        _classification(row)
    if row is not None:
        _morphology(row)
        _spectrum(row)
        _provenance_and_review(row)


def _level_summary(loc, dl, samp, ds, reg, dr) -> None:
    def ident(x):
        return int(R.likely_microplastic_mask(x).sum())

    cards([(f"Location · {loc.replace('_', ' ')}", f"{len(dl):,}", f"particles; {ident(dl):,} identified microplastics", TEAL),
           ("Sample", f"{len(ds):,}", f"particles; {ident(ds):,} identified microplastics", "#0f766e"),
           (f"Region {reg}", f"{len(dr):,}", f"particles; {ident(dr):,} identified microplastics", INDIGO_2),
           ("Sample mass basis", f"{R.sample_mass_kg(loc, samp):g} kg", "used for particles-per-kg", "#475569")])  # fmt: skip


def _region_map(loc, samp, reg, dr, pid) -> None:
    imgs = P.region_images(loc, samp, int(reg))
    if not imgs:
        st.info("No region images are available for this region.")
        return
    if st.session_state.get("px_layer") not in imgs:
        st.session_state.pop("px_layer", None)
    ch = st.segmented_control("Image layer", list(imgs), default=list(imgs)[0], key="px_layer")
    ch = ch or list(imgs)[0]
    uri, w, h = _img_uri(str(imgs[ch]))
    pos = P.region_positions(loc, samp, reg).merge(
        dr[["particle_id", "polymer", "polymer_confidence"]], on="particle_id"
    )
    fig = go.Figure()
    fig.add_layout_image(dict(source=uri, x=0, y=0, sizex=w, sizey=h, xref="x", yref="y", layer="below",
                              sizing="stretch"))  # fmt: skip
    opacity = st.slider("Marker opacity", 0.0, 1.0, 0.85, 0.05, key="px_opacity")
    if len(pos):
        pos = pos.assign(x=pos["cx"] * w / pos["coco_w"], y=pos["cy"] * h / pos["coco_h"])
        pos["polymer"] = pos["polymer"].fillna("Unclassified (failed)")
        for p in R.sort_polymers(pos["polymer"].unique()):
            q = pos[pos["polymer"] == p]
            fig.add_trace(go.Scatter(x=q["x"], y=q["y"], mode="markers", name=p, customdata=q[["particle_id"]],
                                     marker=dict(size=9, color=POLYMER_COLORS.get(p, "#94a3b8"), opacity=opacity,
                                                 line=dict(width=1, color="white")),
                                     hovertemplate="Particle #%{customdata[0]}<br>" + p + "<extra></extra>"))  # fmt: skip
        sel = pos[pos["particle_id"] == pid]
        if len(sel):
            fig.add_trace(go.Scatter(x=sel["x"], y=sel["y"], mode="markers", name="Selected", hoverinfo="skip",
                                     marker=dict(size=26, color="rgba(0,0,0,0)", line=dict(width=3, color="#facc15"))))  # fmt: skip
    fig.update_xaxes(range=[0, w], visible=False)
    fig.update_yaxes(range=[h, 0], visible=False, scaleanchor="x")
    fig.update_layout(height=560, margin=dict(l=0, r=0, t=8, b=0), legend=dict(orientation="h", y=-0.02),
                      dragmode="pan", clickmode="event+select")  # fmt: skip
    st.plotly_chart(
        fig, width="stretch", key=K_MAP, on_select=_on_map_select, selection_mode="points"
    )
    missing = len(dr) - len(pos)
    if not ui.is_presentation():
        st.caption(f"Region {reg}, {ch.lower()} mosaic. Click a particle to open its passport."
                   + (f" {missing} particle(s) have no recorded position and are not drawn." if missing > 0 else ""))  # fmt: skip


def _outcome(row) -> tuple[str, str]:
    one = pd.DataFrame([row])
    if bool(row["failed"]):
        return "Failed measurement", "#b91c1c"
    if bool(R.likely_microplastic_mask(one).iloc[0]):
        return "Identified microplastic", "#15803d"
    if row["polymer"] == R.NON_PLASTIC_LABEL:
        return "Non-plastic material", "#64748b"
    if bool(R.default_filter_mask(one).iloc[0]):
        return "Meets standard criteria", TEAL
    return "Below classification criteria", "#b45309"


def _passport_header(row) -> None:
    ppid = P.passport_id(row["sample"], row["region"], row["particle_id"])
    outcome, oc = _outcome(row)
    status = W.current_status(ppid)
    poly = row["polymer"] if isinstance(row["polymer"], str) else "Unclassified"
    st.markdown(
        f'<div class="card" style="--accent:{POLYMER_COLORS.get(poly, "#94a3b8")}">'
        f'<div class="label">Particle passport</div><div class="value" style="font-size:1.35rem">{poly}</div>'
        f'<div class="hint" style="font-family:ui-monospace,SFMono-Regular,Menlo,monospace">{ppid}</div>'
        f'<div style="margin-top:8px">{badge(outcome, oc)} {badge(status, STATUS_COLOURS[status])} '
        f"{badge(P.source_kind(row['sample']), '#475569')}</div></div>",
        unsafe_allow_html=True,
    )
    st.write("")


def _fmt(v, f="{:.2f}", na="not reported"):
    return na if v is None or (isinstance(v, float) and np.isnan(v)) or pd.isna(v) else f.format(v)


def _classification(row) -> None:
    cand = P.candidates(row["location"], row["sample"], row["region"], row["particle_id"])
    q, c = row["spectral_quality"], row["polymer_confidence"]
    checks = [("Valid measurement (not failed or signal-dropped)", not bool(row["failed"])),
              ("Spectral quality ≥ 0.5" + (" (no score reported)" if pd.isna(q) else ""), bool(pd.isna(q) or q >= 0.5)),
              ("Match confidence ≥ 0.5", bool(pd.notna(c) and c >= 0.5)),
              ("Classified as a plastic polymer", bool(row["is_plastic"]) if pd.notna(row["is_plastic"]) else False)]  # fmt: skip
    st.markdown("**Classification** (predicted)")
    st.markdown("".join(f"<div style='font-size:0.88rem;margin:2px 0'>{'✓' if ok else '✗'}&nbsp; {t}</div>"
                        for t, ok in checks), unsafe_allow_html=True)  # fmt: skip
    st.caption(f"Match confidence {_fmt(c)} · spectral quality {_fmt(q)}")
    if len(cand):
        top = cand.head(6).iloc[::-1]
        fig = go.Figure(go.Bar(x=top["probability"], y=top["polymer"], orientation="h",
                               marker_color=[POLYMER_COLORS.get(p, "#94a3b8") for p in top["polymer"]],
                               text=[f"{v:.3f}" for v in top["probability"]], textposition="outside",
                               customdata=top["class_name"], hovertemplate="%{customdata}: %{x:.4f}<extra></extra>"))  # fmt: skip
        fig.update_traces(cliponaxis=False)
        fig.update_layout(height=250, title="Alternative polymer candidates<br><sup>classifier probability per class</sup>",
                          xaxis=dict(range=[0, 1.12], title="probability"), margin=dict(l=8, r=8, t=56, b=36))  # fmt: skip
        st.plotly_chart(fig, width="stretch")
        if len(cand) > 1:
            margin = cand["probability"].iloc[0] - cand["probability"].iloc[1]
            st.caption(f"Runner-up: {cand['polymer'].iloc[1]} ({cand['probability'].iloc[1]:.3f}); "
                       f"margin to the assigned class {margin:.3f}.")  # fmt: skip
    else:
        st.caption("No class probabilities were recorded for this particle.")


def _morphology(row) -> None:
    st.markdown("### Morphology (measured from the segmentation mask)")
    sc = R.shape_class(pd.Series([row["aspect_ratio"]]), pd.Series([row["circularity"]])).iloc[0]
    cards([("Area", _fmt(row["area_um2"], "{:,.0f} µm²", "n/a"), "segmented outline", TEAL),
           ("Maximum Feret diameter", _fmt(row["feret_max_um"], "{:,.1f} µm", "n/a"), "largest outline span", INDIGO_2),
           ("Major × minor axis", f"{_fmt(row['major_axis_um'], '{:,.1f}', 'n/a')} × {_fmt(row['minor_axis_um'], '{:,.1f}', 'n/a')} µm",
            "minimum-area rectangle", "#0f766e"),
           ("Shape", sc if isinstance(sc, str) else "n/a",
            f"aspect ratio {_fmt(row['aspect_ratio'])}, circularity {_fmt(row['circularity'])}", "#d97706")])  # fmt: skip
    pos = P.position(row["location"], row["sample"], row["region"], row["particle_id"])
    imgs = P.region_images(row["location"], row["sample"], int(row["region"]))
    if pos and imgs:
        cols = st.columns(len(imgs))
        for col, (name, path) in zip(cols, imgs.items(), strict=True):
            col.image(
                _crop(str(path), pos["cx"] / pos["w"], pos["cy"] / pos["h"]),
                caption=name,
                width="stretch",
            )
        if not ui.is_presentation():
            st.caption(
                "Crops are centred on the particle centroid in the downsampled region mosaic."
            )


def _peaks(x: np.ndarray, y: np.ndarray, k: int = 6) -> list[tuple[float, float]]:
    try:
        from scipy.signal import find_peaks
    except ImportError:
        return []
    rng = float(np.ptp(y)) or 1.0
    idx, prop = find_peaks(y, prominence=0.06 * rng, distance=max(len(y) // 60, 1))
    top = idx[np.argsort(prop["prominences"])[::-1][:k]]
    return [(float(x[i]), float(y[i])) for i in sorted(top)]


def _spectrum(row) -> None:
    st.markdown("### FTIR spectrum")
    sp = P.spectrum(row["location"], row["sample"], int(row["region"]), int(row["particle_id"]))
    if sp is None:
        st.info("No spectrum is stored for this particle.")
        return
    x, y = sp
    poly = row["polymer"] if isinstance(row["polymer"], str) else None
    fig = go.Figure()
    ref = (
        P.location_polymer_mean(row["location"], poly)
        if poly and poly != R.NON_PLASTIC_LABEL
        else None
    )
    show_ref = ref is not None and st.toggle(
        f"Compare with the location mean for {poly}", value=True, key="px_ref"
    )
    if show_ref:
        rx, ry, n = ref
        fig.add_trace(go.Scatter(x=rx, y=ry, mode="lines", line=dict(color="#94a3b8", width=1.4, dash="dot"),
                                 name=f"{row['location'].replace('_', ' ')} mean, {poly} (n = {n})"))  # fmt: skip
    fig.add_trace(go.Scatter(x=x, y=y, mode="lines", line=dict(color=POLYMER_COLORS.get(poly, TEAL), width=2),
                             name="This particle"))  # fmt: skip
    for px_, py_ in _peaks(x, y):
        fig.add_annotation(x=px_, y=py_, text=f"{px_:.0f}", showarrow=True, arrowhead=0, ax=0, ay=-18,
                           font=dict(size=11, color="#0b1728"), arrowcolor=MUTED)  # fmt: skip
    lo, hi = float(np.min(x)), float(np.max(x))
    rng = st.slider(
        "Wavenumber range (cm⁻¹)", lo, hi, (lo, hi), step=10.0, key=f"px_wn_{lo:.0f}_{hi:.0f}"
    )
    fig.update_xaxes(range=[rng[1], rng[0]], title=WAVENUMBER_AXIS)
    fig.update_layout(height=380, yaxis_title="Absorbance (background-subtracted)", legend=dict(orientation="h", y=1.12),
                      margin=dict(l=56, r=16, t=40, b=48))  # fmt: skip
    st.plotly_chart(fig, width="stretch")
    if not ui.is_presentation():
        st.caption("Background subtraction is performed by the laboratory pipeline before classification. Stored at "
                   "16-bit precision per spectrum. Peak labels mark local maxima, not band assignments.")  # fmt: skip
    ppid = P.passport_id(row["sample"], row["region"], row["particle_id"])
    b1, b2, _ = st.columns([1, 1, 2])
    b1.download_button("Download spectrum (CSV)", pd.DataFrame({"wavenumber_cm-1": x, "absorbance": y}).to_csv(index=False),
                       f"{ppid}_spectrum.csv", "text/csv", key="px_dl_spec")  # fmt: skip
    from views.spectral_similarity import find_similar_to_particle

    b2.button("Find similar spectra", key="px_similar", icon=":material/join_inner:", on_click=find_similar_to_particle,
              args=(row["location"], row["sample"], int(row["region"]), int(row["particle_id"])))  # fmt: skip


def _provenance_and_review(row) -> None:
    ppid = P.passport_id(row["sample"], row["region"], row["particle_id"])
    pos = P.position(row["location"], row["sample"], row["region"], row["particle_id"])
    reg_dir = P.region_dir(row["location"], row["sample"], int(row["region"]))
    prov = P.provenance()
    t1, t2 = st.tabs(["Record and provenance", "Review and annotations"])
    with t1:
        facts = {"Particle identifier": ppid, "Location": row["location"].replace("_", " "), "Sample": row["sample"],
                 "Collection date (from sample name)": str(row["sample_date"]) if pd.notna(row["sample_date"]) else "not recorded",
                 "Replicate": _fmt(row["replicate"], "{:.0f}", "not recorded"), "Imaging region": int(row["region"]),
                 "Particle number in region": int(row["particle_id"]),
                 "Centroid (segmentation image pixels)": f"x {pos['cx']:.0f}, y {pos['cy']:.0f} of {pos['w']:.0f} × {pos['h']:.0f}" if pos else "not recorded",
                 "Source": P.source_kind(row["sample"]),
                 "Region record": reg_dir.name if reg_dir else "not packaged",
                 "Analysis version": prov["rules"]}  # fmt: skip
        if ui.is_technical():
            facts["Dataset build"] = prov["gold_run"]
        st.table(pd.DataFrame({"Field": list(facts), "Value": [str(v) for v in facts.values()]}))
        if not ui.is_presentation():
            st.caption("Hyperspectral pixel spectra are not linked to individual particles: the particle mosaics and the "
                       "focal-plane-array tiles have no recorded spatial registration.")  # fmt: skip
        export = {"particle": ppid, "record": {k: (None if pd.isna(v) else (v.item() if hasattr(v, "item") else v))
                                               for k, v in row.items() if k not in ("sample_date",)},
                  "sample_date": str(row["sample_date"]) if pd.notna(row["sample_date"]) else None,
                  "candidates": P.candidates(row["location"], row["sample"], row["region"], row["particle_id"]).to_dict("records"),
                  "provenance": {**prov, "region_record": reg_dir.name if reg_dir else None},
                  "reviews": W.reviews(ppid).to_dict("records")}  # fmt: skip
        st.download_button("Download passport (JSON)", json.dumps(export, indent=2, default=str), f"{ppid}.json",
                           "application/json", key="px_dl_json")  # fmt: skip
    with t2:
        hist = W.reviews(ppid)
        if ui.is_presentation():
            st.markdown(f"Review status: **{W.current_status(ppid)}**")
        else:
            with st.form(f"review_{ppid}", clear_on_submit=True):
                a, b = st.columns([1, 1])
                status = a.selectbox(
                    "Validation status",
                    W.REVIEW_STATUSES,
                    index=W.REVIEW_STATUSES.index(W.current_status(ppid)),
                )
                author = b.text_input("Reviewer", key="px_reviewer_name")
                note = st.text_area(
                    "Annotation", placeholder="Observation, hypothesis or reason for the decision"
                )
                if st.form_submit_button("Save review", type="primary"):
                    try:
                        W.add_review(ppid, status, note, author)
                        st.success("Review saved.")
                        hist = W.reviews(ppid)
                    except ValueError as e:
                        st.error(str(e).capitalize() + ".")
            st.caption(
                "Reviews are kept as an append-only history on this computer; the particle record is never changed."
            )
        if len(hist):
            st.dataframe(hist.rename(columns={"status": "Status", "note": "Annotation", "author": "Reviewer",
                                              "recorded_at": "Recorded (UTC)"}).drop(columns=["particle"]),
                         hide_index=True, width="stretch")  # fmt: skip
        else:
            st.caption("No reviews recorded yet.")
