"""Particle filters shared by every particle page (standard criteria: same defaults and order of application as the reference implementation).

Returns (scope_df, filtered_df): scope = selected locations/samples only (QC views read this, so a quality
distribution is never computed from data already thresholded on quality); filtered = scope after Gavin's
failed / quality / confidence / size / polymer refinement (ftir_platform.gavin.rules.default_filter_mask).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import streamlit as st
from data import particle_loader as P

from ftir_platform.gavin import rules as R

from . import ui
from .theme import POLYMER_COLORS

DEFAULTS = {"pf_quality": R.DEFAULT_QUALITY_THRESHOLD, "pf_unscored": True,
            "pf_confidence": R.DEFAULT_CONFIDENCE_THRESHOLD, "pf_nonplastic": False}  # fmt: skip


def render() -> tuple[pd.DataFrame, pd.DataFrame]:
    parts = P.particles()
    for k, v in DEFAULTS.items():
        st.session_state.setdefault(k, v)
    if ui.is_presentation():  # findings use the standard criteria; no controls on screen
        for k, v in DEFAULTS.items():
            st.session_state[k] = v
        st.session_state.pop("pf_samples", None)
        st.session_state.pop("pf_polymers", None)
        st.session_state["pf_locations"] = sorted(parts["location"].unique())
        st.session_state.pop("pf_feret", None)
    sb = st.sidebar.expander("Classification criteria", expanded=not ui.is_presentation())
    sb.caption(
        "Defaults are the standard classification criteria. Filters change what is shown, never the records."
    )
    locs = sorted(parts["location"].unique())
    st.session_state.setdefault("pf_locations", locs)
    chosen = sb.multiselect("Locations", locs, key="pf_locations")
    samples = sorted(parts.loc[parts["location"].isin(chosen), "sample"].unique())
    sel_samples = sb.multiselect(
        "Samples (empty = all in the chosen locations)", samples, key="pf_samples"
    )
    polys = R.sort_polymers(
        p for p in parts["polymer"].dropna().unique() if p != R.NON_PLASTIC_LABEL
    )
    sel_polys = sb.multiselect("Polymer types (empty = all)", polys, key="pf_polymers")
    sb.checkbox("Include Non-plastic/Other particles", key="pf_nonplastic")
    sb.slider("Minimum spectral quality (interpretable)", 0.0, 1.0, step=0.05, key="pf_quality",
              help="Particles scored below this are treated as noisy and hidden.")  # fmt: skip
    sb.checkbox("Include particles with no quality score", key="pf_unscored",
                help="Some classifier schemas do not report quality; they are kept unless you untick this.")  # fmt: skip
    sb.slider("Minimum match confidence", 0.0, 1.0, step=0.05, key="pf_confidence",
              help="Top polymer probability. Failed measurements are excluded at every setting.")  # fmt: skip
    fer = parts["feret_max_um"].dropna()
    hi = float(np.ceil(fer.max())) if len(fer) else 1.0
    st.session_state.setdefault("pf_feret", (0.0, hi))
    feret = sb.slider("Max Feret diameter (µm)", 0.0, hi, key="pf_feret",
                      help="Particles without a shape measurement always pass.")  # fmt: skip

    scope = parts[parts["location"].isin(chosen)]
    if sel_samples:
        scope = scope[scope["sample"].isin(sel_samples)]
    keep = R.default_filter_mask(scope, None, quality_threshold=st.session_state.pf_quality,
                                 include_unknown=st.session_state.pf_unscored,
                                 confidence_threshold=st.session_state.pf_confidence,
                                 show_nonplastic=st.session_state.pf_nonplastic, feret_range=tuple(feret))  # fmt: skip
    filtered = scope[keep]
    if sel_polys:
        k2 = filtered["polymer"].isin(sel_polys) | filtered["polymer"].isna()
        if st.session_state.pf_nonplastic:
            k2 |= filtered["polymer"] == R.NON_PLASTIC_LABEL
        filtered = filtered[k2]
    sb.caption(n_caption(filtered))
    prov = P.provenance()
    ui.technical_note(
        f"Analysis version {prov['rules']} · dataset build {prov['gold_run']}", where=sb
    )
    return scope, filtered


def n_caption(df: pd.DataFrame, label: str = "particles") -> str:
    return (f"n = {len(df):,} {label} · {df['sample'].nunique():,} sample(s) · "
            f"{df['location'].nunique():,} location(s)")  # fmt: skip


def polymer_colors() -> dict[str, str]:
    return dict(POLYMER_COLORS)


def unavailable_notice() -> None:
    st.info(
        "The particle analysis dataset is not loaded. Start the platform with a verified dataset build "
        "(see System Information)."
    )
