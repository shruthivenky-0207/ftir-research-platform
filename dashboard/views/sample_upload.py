import hashlib
import json
from datetime import UTC, datetime

import numpy as np
import pandas as pd
import streamlit as st
from components.charts import (
    density_map_figure,
    donut_figure,
    grid_from,
    heatmap_figure,
    spectrum_figure,
    spread_band_figure,
)
from components.metrics import provenance_badge
from components.theme import STATUS_COLORS, STATUS_LABELS, cards, intro, pixel_name
from data.sample_validator import MAX_BYTES, SampleError, validate_sample

from ftir_platform.gold.configuration import QCConfig
from ftir_platform.gold.spectral_qc import classify, spectrum_metrics


def summary_document(s, rep, sha256: str) -> dict:
    Y = np.asarray(s.spectra, dtype=np.float64)
    with np.errstate(all="ignore"):
        ymax = np.nanmax(Y, axis=1)
    out = {
        "generated_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "tool": "FTIR Lab Explorer (local)",
        "file": rep.filename, "sha256": sha256, "file_type": rep.file_type,
        "provenance": s.provenance_label, "processing": s.processing,
        "measurement_type": rep.value_kind, "measurement_type_source": rep.value_kind_source,
        "n_spectra": rep.n_spectra, "n_points": rep.n_points,
        "wavenumber_min_cm1": rep.axis_min, "wavenumber_max_cm1": rep.axis_max, "axis_order": rep.axis_order,
        "pixel_coordinates": rep.has_coordinates,
        "nonfinite_values": rep.nonfinite_values, "spectra_with_nonfinite": rep.spectra_with_nonfinite,
        "constant_spectra": rep.constant_spectra,
        "max_value_median": float(np.nanmedian(ymax)) if ymax.size else None,
        "warnings": rep.warnings, "notes": s.notes,
        "disclaimer": "Local exploratory summary. Not laboratory-approved QC; no polymer identification performed.",
    }  # fmt: skip
    if rep.value_kind == "absorbance":
        out["spectra_max_ab_gt_2_5"] = int((np.nan_to_num(ymax, nan=-1) > 2.5).sum())
    return out


def render(s_active, ctx):
    st.header("Sample Management")
    intro("Bring a measurement from the instrument and inspect it straight away. The file is read into this computer's "
          f"memory only: <b>nothing is sent to AWS, Databricks or anywhere else</b>. Size limit {MAX_BYTES // (1024 * 1024)} MB.<br>"
          "<b>Works with:</b> Bruker instrument files ending in <code>.0</code> (best: gives a pixel map), and tables "
          "(<code>.csv</code>, <code>.txt</code>, <code>.parquet</code>) with a wavenumber column plus one column per spectrum, "
          "or one spectrum per row. <b>Not supported:</b> HDF5 cubes and NPZ exports (their absorbance can't be verified).")  # fmt: skip
    kind = st.selectbox("If the file doesn't say what it measured, choose it here",
                        ["unknown", "absorbance", "transmittance"],
                        format_func={"unknown": "I'm not sure (label as unknown)", "absorbance": "Absorbance",
                                     "transmittance": "Transmittance (share of light passing through)"}.get)  # fmt: skip
    up = st.file_uploader(
        "Drop a sample file here", type=["0", "csv", "txt", "parquet", "hdf5", "h5", "npz"]
    )
    if up is None:
        st.info(
            "No file chosen yet. To practise, use a file from the dashboard's demo_samples folder."
        )
        return
    data = up.getvalue()
    sha = hashlib.sha256(data).hexdigest()
    try:
        s, rep = validate_sample(data, up.name, declared_kind=kind)
    except SampleError as e:
        st.error(f"**{up.name} could not be loaded.** {e}")
        return
    st.session_state["uploaded_set"] = s
    from intelligence.sample_registry import upload_record

    st.session_state["uploaded_record"] = upload_record(
        up.name, rep.n_spectra, rep.file_type, sha, rep.value_kind
    )
    if (
        st.session_state.get("uploaded_sha") != sha
    ):  # new file: rerun once so the sidebar offers it immediately
        st.session_state["uploaded_sha"] = sha
        st.rerun()
    st.success(f"Loaded **{up.name}** (file fingerprint {sha[:16]}…). To use it on the other pages, choose "
               "*Your uploaded sample* in the left panel; the Research Copilot then answers about this file (it gets a temporary "
               "registry entry and is never classified as a polymer or uploaded anywhere).")  # fmt: skip
    provenance_badge(s)
    cards([("Spectra in the file", f"{rep.n_spectra:,}", "", "#1f6f8b"),
           ("Points per spectrum", f"{rep.n_points:,}", "", "#3a9bc1"),
           ("Infrared range", f"{rep.axis_max:,.0f} → {rep.axis_min:,.0f}", "waves per centimetre (cm⁻¹)", "#c98a1b"),
           ("Measurement type", rep.value_kind.capitalize(), rep.value_kind_source, "#2a8c82"),
           ("Missing or broken values", f"{rep.nonfinite_values:,}", f"in {rep.spectra_with_nonfinite} spectra", "#b42318"),
           ("Completely flat spectra", f"{rep.constant_spectra:,}", "usually dead pixels", "#c8326b"),
           ("Pixel positions", "Yes" if rep.has_coordinates else "No", "needed for the pixel map", "#6d4c9f"),
           ("File type", rep.file_type, up.name, "#6e8b2a")])  # fmt: skip
    for w in rep.warnings:
        st.warning(w)

    left, right = st.columns(2)
    if s.value_kind == "absorbance":
        status, _ = classify(spectrum_metrics(np.asarray(s.spectra), s.axis), QCConfig())
        plain = pd.Series(status).map(STATUS_LABELS)
        counts = {k: int((plain == k).sum()) for k in STATUS_COLORS if (plain == k).any()}
        left.plotly_chart(
            donut_figure(counts, "Automatic quality check (exploratory)", f"{s.n:,}<br>spectra"),
            width="stretch",
        )
    else:
        left.info("The automatic quality check needs absorbance values.")
    right.plotly_chart(
        spread_band_figure(s.axis, s.spectra, s.y_label, "Typical spectrum and spread"),
        width="stretch",
    )
    n_show = min(s.n, 8)
    idxs = list(range(0, s.n, max(1, s.n // n_show)))[:n_show]

    def lab(i):
        return (
            pixel_name(s.meta.pixel_row[i], s.meta.pixel_col[i])
            if rep.has_coordinates
            else str(s.meta.spectrum_id[i])
        )

    st.plotly_chart(spectrum_figure(s.axis, [(lab(i), s.spectra[i]) for i in idxs], s.y_label,
                                    f"{len(idxs)} of {s.n:,} spectra, evenly spread through the file"), width="stretch")  # fmt: skip
    if s.n >= 20:
        st.plotly_chart(
            density_map_figure(s.axis, s.spectra, s.y_label, "Where all the values concentrate"),
            width="stretch",
        )
    if rep.has_coordinates:
        with np.errstate(all="ignore"):
            mx = np.nanmax(np.asarray(s.spectra, float), axis=1)
        g = grid_from(s.meta, mx, int(s.meta.pixel_row.max()) + 1, int(s.meta.pixel_col.max()) + 1)
        st.plotly_chart(
            heatmap_figure(
                g,
                f"Highest {s.y_label.split(' (')[0].lower()} in each pixel",
                "highest",
                height=460,
            ),
            width="stretch",
        )
    doc = summary_document(s, rep, sha)
    d1, d2 = st.columns(2)
    d1.download_button("Download the summary (structured data file)", json.dumps(doc, indent=2).encode(),
                       file_name=f"{s.name}_summary.json", mime="application/json")  # fmt: skip
    md = "\n".join(f"- **{k}**: {v}" for k, v in doc.items())
    d2.download_button("Download the summary (readable text document)", f"# Sample summary: {up.name}\n\n{md}\n".encode(),
                       file_name=f"{s.name}_summary.md", mime="text/markdown")  # fmt: skip
    with st.expander("See everything in the summary"):
        st.dataframe(
            pd.DataFrame({"Item": list(doc), "Value": [str(v) for v in doc.values()]}),
            hide_index=True,
            width="stretch",
        )
