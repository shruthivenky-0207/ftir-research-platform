"""FTIR Research Intelligence: local Streamlit application (no cloud access).

Run from the repository root:
    .venv/bin/streamlit run dashboard/app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import os  # noqa: E402

import streamlit as st  # noqa: E402

st.set_page_config(
    page_title="FTIR Research Intelligence",
    page_icon=":material/biotech:",
    layout="wide",
    initial_sidebar_state="expanded",
)

if os.environ.get("FTIR_BUNDLE_VOLUME"):  # Databricks App only; never set locally

    @st.cache_resource(show_spinner="Loading FTIR data bundle from Unity Catalog volume...")
    def _bundle():
        import cloud_bootstrap

        return cloud_bootstrap.ensure_bundle()

    _bundle()
from components import linked_selection, ui  # noqa: E402
from components import research_copilot as copilot  # noqa: E402
from components.filters import select_dataset  # noqa: E402
from components.metrics import provenance_badge  # noqa: E402
from components.theme import apply_page_style  # noqa: E402
from views import (  # noqa: E402
    anomaly_investigator,
    compare_locations,
    copilot_page,
    data_provenance,
    glossary,
    location_deep_dive,
    methodology,
    particle_explorer,
    particle_overview,
    particle_quality,
    preprocessing_comparison,
    quality_control,
    research_overview,
    sample_intelligence,
    sample_upload,
    spatial_explorer,
    spectral_explorer,
    spectral_similarity,
    system_info,
)

ui.install_vocabulary()

# label -> (short key, module, Material icon). Only modules that are implemented appear here.
NAV = {
    "Research Intelligence": {
        "Research Overview": ("overview", research_overview, ":material/dashboard:"),
        "Particle Analytics": ("particles", particle_overview, ":material/scatter_plot:"),
        "Location Comparison": ("compare", compare_locations, ":material/compare_arrows:"),
        "Location Profiles": ("deepdive", location_deep_dive, ":material/location_on:"),
        "Particle Explorer": ("passport", particle_explorer, ":material/biotech:"),
        "Sample Intelligence": ("sample", sample_intelligence, ":material/science:"),
    },
    "Scientific Analysis": {
        "Spectral Explorer": ("spectral", spectral_explorer, ":material/show_chart:"),
        "Hyperspectral Imaging": ("spatial", spatial_explorer, ":material/grid_on:"),
        "Spectral Similarity": ("similarity", spectral_similarity, ":material/join_inner:"),
    },
    "Validation & Discovery": {
        "Particle Quality": ("particle_qc", particle_quality, ":material/verified:"),
        "Spectral Quality": ("quality", quality_control, ":material/fact_check:"),
        "Anomaly Investigation": ("anomaly", anomaly_investigator, ":material/troubleshoot:"),
        "Preprocessing Laboratory": ("preprocessing", preprocessing_comparison, ":material/tune:"),
    },
    "Research Workspace": {
        "Research Copilot": ("copilot", copilot_page, ":material/forum:"),
    },
    "Scientific Records": {
        "Data Provenance": ("provenance", data_provenance, ":material/account_tree:"),
        "Analytical Methodology": ("methodology", methodology, ":material/menu_book:"),
        "Sample Management": ("upload", sample_upload, ":material/upload_file:"),
        "Glossary": ("glossary", glossary, ":material/dictionary:"),
        "System Information": ("system", system_info, ":material/info:"),
    },
}
PAGES = {label: v for group in NAV.values() for label, v in group.items()}
GROUP_OF = {label: g for g, items in NAV.items() for label in items}
linked_selection.PAGE_KEYS.update({short: label for label, (short, _, _) in PAGES.items()})
NO_DATA_NEEDED = {"Research Overview", "Particle Analytics", "Location Comparison", "Location Profiles",
                  "Particle Explorer", "Spectral Similarity",
                  "Particle Quality", "Research Copilot", "Analytical Methodology", "Sample Management",
                  "Glossary", "System Information"}  # fmt: skip
NO_COPILOT = {"Research Copilot", "Glossary", "Analytical Methodology", "System Information"}

if st.session_state.get("page") not in PAGES:
    st.session_state["page"] = "Research Overview"
st.session_state.setdefault(ui.MODE_KEY, "Research")
page = st.session_state["page"]
presenting = ui.is_presentation()
apply_page_style(presentation=presenting)


def _go(label: str) -> None:
    st.session_state["page"] = label


sb = st.sidebar
sb.markdown('<div class="brand"><div class="name">FTIR Research Intelligence</div>'
            '<div class="sub">Microplastics Discovery &amp; Environmental Analytics</div>'
            '<div class="inst">Texas A&amp;M University | Microplastics Research</div></div>',
            unsafe_allow_html=True)  # fmt: skip
sb.segmented_control("Interface mode", ui.MODES, key=ui.MODE_KEY, label_visibility="collapsed",
                     help="Presentation: findings only. Research: interactive exploration. "
                          "Technical: processing versions and provenance detail.")  # fmt: skip
for group, items in NAV.items():
    with sb.expander(group, expanded=(group == GROUP_OF[page] or group == "Research Intelligence")):
        for label, (short, _, icon) in items.items():
            st.button(label, key=f"nav_{short}", icon=icon, on_click=_go, args=(label,),
                      type="primary" if label == page else "secondary", width="stretch")  # fmt: skip

s, ctx = None, None
SPECTRAL_CONTEXT = {
    "Research Copilot",
    "Sample Management",
    "Spectral Similarity",
}  # pages that read the selected spectra
if page not in NO_DATA_NEEDED or (page in SPECTRAL_CONTEXT and not presenting):
    sb.divider()
    s, ctx = select_dataset()
    if s is not None and ui.is_technical():
        provenance_badge(s, where=sb)
if msg := st.session_state.pop("nav_message", None):
    st.toast(msg)

module = PAGES[page][1]
if page in NO_DATA_NEEDED or s is not None:
    bar = st.container()  # filled after the page runs, so it shows the context the page just set
    module.render(s, ctx)
    if page not in NO_COPILOT and not presenting and s is not None:
        with bar:
            copilot.context_bar()
else:
    st.info("No spectra are available yet. Open Sample Management to load a measurement file.")

if page not in NO_COPILOT and not presenting:
    st.divider()
    with st.expander("Ask the Research Copilot about this view",
                     expanded=bool(st.session_state.get("copilot_history"))):  # fmt: skip
        copilot.panel(f"cp_{PAGES[page][0]}", compact=True)
