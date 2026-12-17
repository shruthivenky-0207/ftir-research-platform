import pandas as pd
import streamlit as st
from components import ui
from components.charts import stage_bars_figure
from components.metrics import provenance_badge
from components.theme import cards, intro, pill
from data import local_loader as L


@st.cache_data(show_spinner=False)
def _tiles():
    return L.tiles_lineage()


@st.cache_data(show_spinner=False)
def _runs():
    r = L.gold_runs()
    keep = [
        "config_name",
        "status",
        "n_input",
        "n_processed",
        "n_excluded",
        "n_invalid",
        "started_at",
    ]
    if not len(r):
        return r
    r = r[[c for c in keep if c in r]].copy()
    return r.rename(columns={"config_name": "Method used", "status": "Result", "n_input": "Spectra in",
                             "n_processed": "Spectra cleaned", "n_excluded": "Set aside", "n_invalid": "Unusable",
                             "started_at": "Started"})  # fmt: skip


STEPS = [("Laboratory archive", "21,265 instrument and imaging files from the laboratory's shared archive"),
         ("Original Instrument Records", "Byte-exact, checksum-verified, write-protected copies of every original file"),
         ("Processed Spectral Dataset", "3,056,640 decoded and validated pixel spectra"),
         ("Particle Analysis Dataset", "Particles, samples, locations and quality, under the identification criteria"),
         ("This platform", "Reads a verified copy; never modifies the records above")]  # fmt: skip


def render(s, ctx):
    st.header("Data Provenance")
    intro(
        "Every spectrum can be traced to the exact original instrument file, with a checksum at each step."
    )
    provenance_badge(s)
    from components.research_copilot import tool_context
    from copilot.tool_registry import run_tool

    ev = run_tool("get_data_provenance", {}, tool_context())
    st.subheader("Lineage of the selected spectrum")
    st.markdown(ev.answer)
    if ev.rows:
        st.dataframe(pd.DataFrame(ev.rows).astype(str), hide_index=True, width="stretch")
    cols = st.columns(len(STEPS))
    colours = ["#64748b", "#0e7490", "#0891b2", "#6366f1", "#0f766e"]
    for i, (col, (title, text), c) in enumerate(zip(cols, STEPS, colours, strict=True)):
        col.markdown(f'<div class="card" style="--accent:{c}"><div class="label">Step {i + 1}</div>'
                     f'<div class="value" style="font-size:1.0rem">{title}</div><div class="hint" style="font-size:0.8rem">{text}</div></div>',
                     unsafe_allow_html=True)  # fmt: skip
    st.write("")
    summ = L.profile_summary()
    total = summ.get("n_spectra", 3056640)
    pilot = len(ctx["index"]) if ctx.get("kind") == "pilot" else 36864
    runs = L.gold_runs()
    done = runs[runs.status == "COMMITTED"] if len(runs) else runs
    cleaned = int(done.n_processed.max()) if len(done) else 0
    stages = [("Decoded spectra in the project (Silver)", total, "#6d4c9f"),
              ("Spectra included in this dashboard", pilot, "#2a8c82"),
              ("Cleaned in the trial run (Gold trial)", cleaned, "#c98a1b"),
              ("Set aside by the quality check", max(pilot - cleaned, 0), "#b42318")]  # fmt: skip
    st.plotly_chart(
        stage_bars_figure(stages, "How many spectra reached each stage"), width="stretch"
    )
    st.caption("Pixel-level reference-library identification is not yet available (no laboratory-approved reference "
               "library). Particle identification uses the classification criteria described in Analytical Methodology.")  # fmt: skip

    if ctx.get("kind") != "pilot":
        st.markdown(pill("Uploaded file", "#c98a1b") + f" {s.source_description}. It exists only in this browser session and is "
                    "not part of the project's stored data.", unsafe_allow_html=True)  # fmt: skip
        return
    tiles = _tiles()
    row = tiles[tiles.source_sha256 == ctx["sha"]]
    bp = s.meta.bronze_path.iloc[0]
    ok = len(row) and bool(row.phase2_sha256_match.iloc[0])
    st.subheader("The selected tile's identity at every step")
    cards([("Archive file identifier", (row.drive_file_id.iloc[0][:14] + "…") if len(row) else "missing", "where the lab stored it", "#3a9bc1"),
           ("Original record", "Fingerprint matches ✔" if ok else "Not verified", "byte-for-byte check against the original", "#4f7a28" if ok else "#b42318"),
           ("Stored version number", (row.s3_version_id.iloc[0][:14] + "…") if len(row) else "missing", "every version retained", "#1f6f8b"),
           ("Decoded spectra", f"{s.n:,}", "decoded by the project's validated file reader", "#6d4c9f")], per_row=4)  # fmt: skip
    st.markdown(f"**Original file:** `{bp}`  \n**File fingerprint (SHA-256):** `{ctx['sha']}`")
    if ui.is_technical():
        st.caption(f"Storage location: s3://qsd-ftir-bronze/raw/ftir_samples/{bp}")
    if len(row) and not ui.is_presentation():
        details = {"Archive file identifier (full)": row.drive_file_id.iloc[0],
                   "Stored version (full)": row.s3_version_id.iloc[0], "Sample name in the file": row.sample_name.iloc[0], "Pixels across × down": f"{row.npx.iloc[0]} × {row.npy.iloc[0]}",
                   "Points per spectrum": row.n_points.iloc[0], "Measurement resolution": f"{row.resolution_cm1.iloc[0]:g} cm⁻¹",
                   "Scans averaged per measurement": row.n_scans.iloc[0],
                   "Range": f"{row.first_wavenumber_cm1.iloc[0]:,.1f} → {row.last_wavenumber_cm1.iloc[0]:,.1f} cm⁻¹"}  # fmt: skip
        st.dataframe(
            pd.DataFrame({"Detail": list(details), "Value": [str(v) for v in details.values()]}),
            hide_index=True,
            width="stretch",
        )
    if ui.is_technical():
        st.subheader("Preliminary processing runs")
        st.dataframe(_runs(), hide_index=True, width="stretch")
    st.info("Sample 261005 (RN0706-4) has no original per-tile instrument files, so it has no pixel spectra in the "
            "Processed Spectral Dataset. Its particle results are included in the Particle Analysis Dataset.")  # fmt: skip
