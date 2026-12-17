"""Real numbers and one real spectrum for the front-door masthead (read from the local Gold bundle)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import streamlit as st
from data import particle_loader as P


@st.cache_data(show_spinner=False)
def masthead_facts() -> list[tuple[str, str]]:
    if not P.available():
        return []
    d = P.particles()
    return [
        ("particles measured", f"{len(d):,}"),
        ("samples", f"{d['sample'].nunique():,}"),
        ("sampling locations", f"{d['location'].nunique():,}"),
        ("pixel spectra in Silver", "3,056,640"),
    ]


@st.cache_data(show_spinner=False)
def masthead_spectrum(limit: int = 400) -> dict | None:
    """Mean shape of the most common confidently identified plastic at its best-sampled location.

    Each spectrum is min-max scaled before averaging, so the trace shows the shared band pattern.
    Only spectra on the most common wavenumber grid are averaged (no resampling).
    """
    if not P.available():
        return None
    d = P.particles()
    ok = d[(d["is_plastic"] == True) & (d["polymer_confidence"] > 0.5)  # noqa: E712
           & (d["spectral_quality"] >= 0.5) & (~d["failed"].astype(bool))]  # fmt: skip
    if ok.empty:
        return None
    polymer = ok["polymer"].value_counts().index[0]
    sub = ok[ok["polymer"] == polymer]
    loc = sub["location"].value_counts().index[0]
    rows = P.spectra_for(loc, sub[sub["location"] == loc], limit=limit)
    if not rows:
        return None
    n_common = pd.Series([len(x) for _, x, _ in rows]).mode().iloc[0]
    rows = [(x, y) for _, x, y in rows if len(x) == n_common and np.isfinite(y).all()]
    x = rows[0][0]
    Y = np.stack([(y - y.min()) / (np.ptp(y) or 1.0) for _, y in rows])
    mean = Y.mean(axis=0)
    mean = (mean - mean.min()) / (np.ptp(mean) or 1.0)
    peaks: list[tuple[float, float]] = []
    try:
        from scipy.signal import find_peaks

        idx, prop = find_peaks(mean, prominence=0.08, distance=max(len(mean) // 40, 1))
        top = idx[np.argsort(prop["prominences"])[::-1][:4]]
        peaks = [(float(x[i]), float(mean[i])) for i in sorted(top)]
    except Exception:  # noqa: BLE001 - peak labels are decoration; the trace stands alone
        peaks = []
    step = max(1, len(x) // 420)
    name = loc.replace("_", " ")
    return {
        "x": x[::step], "y": mean[::step], "peaks": peaks,
        "caption": f"Average spectrum of {len(rows):,} {polymer} particles from {name} "
                   f"(scaled shape, wavenumber cm⁻¹; peaks labelled)",
    }  # fmt: skip
