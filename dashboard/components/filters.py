"""Persistent sidebar: dataset -> sample -> region -> tile -> channel -> pixel. Writes the shared AnalysisContext."""

from __future__ import annotations

import streamlit as st
from data import local_loader as L
from intelligence import calculation_engine as E
from intelligence.scientific_context import SpectrumRef

from .linked_selection import add_comparison, clear_comparison, get_context, set_context
from .theme import CHANNEL_LABELS, STRATUM_LABELS, pixel_name

CHANNELS = {v: k for k, v in CHANNEL_LABELS.items()}  # display label -> internal channel id
REAL_DATASET = "Real laboratory spectra (36 sample tiles)"
UPLOADED_DATASET = "Your uploaded sample (on this computer)"


@st.cache_data(show_spinner=False)
def pilot_index():
    return L.pilot_index()


@st.cache_resource(show_spinner=False, max_entries=12)
def pilot_tile(sha: str, channel: str):
    return L.load_pilot_tile(sha, channel)


@st.cache_resource(show_spinner="Building the sample registry from local manifests...")
def registry():
    return E.registry()


def _region_number(r: str) -> int:
    return int(r.rsplit("reg", 1)[-1])


def _sample_label(folder: str) -> str:
    rec = registry().get(folder.split("_", 1)[0]) or registry().get(folder)
    return rec.display_name if rec else folder


def _pixel_controls(s) -> None:
    if s is None or not s.has_coordinates():
        return
    rows, cols = int(s.meta.pixel_row.max()) + 1, int(s.meta.pixel_col.max()) + 1
    st.session_state.setdefault("pix_row", min(16, rows - 1))
    st.session_state.setdefault("pix_col", min(16, cols - 1))
    st.session_state["pix_row"] = min(int(st.session_state["pix_row"]), rows - 1)
    st.session_state["pix_col"] = min(int(st.session_state["pix_col"]), cols - 1)
    st.sidebar.markdown("**Selected pixel** (click any map to change)")
    c1, c2 = st.sidebar.columns(2)
    c1.number_input("Row", 0, rows - 1, key="pix_row")
    c2.number_input("Column", 0, cols - 1, key="pix_col")


def _comparison_controls(tile_id: str | None) -> None:
    ctx = get_context()
    c1, c2 = st.sidebar.columns([1.3, 1])
    if tile_id and ctx.pixel_row is not None:
        c1.button("Add pixel to comparison", width="stretch",
                  on_click=add_comparison, args=(SpectrumRef(tile_id, ctx.pixel_row, ctx.pixel_col),))  # fmt: skip
    if ctx.comparison:
        c2.button(f"Clear ({len(ctx.comparison)})", on_click=clear_comparison, width="stretch")
        st.sidebar.caption("Comparing: " + ", ".join(f"{c.label}" for c in ctx.comparison))


def select_dataset():
    """Sidebar controls. Returns (SpectralSet, context dict) and refreshes the shared AnalysisContext."""
    sources = L.available_sources()
    options = []
    if sources["pilot"]:
        options.append(REAL_DATASET)
    if "uploaded_set" in st.session_state:
        options.append(UPLOADED_DATASET)
    st.sidebar.markdown("### Spectral selection")
    if not options:
        st.sidebar.error("No spectra found on this computer. Open 'Sample import' to load a file.")
        return None, {"sources": sources}
    if st.session_state.get("dataset_choice") not in options:
        st.session_state.pop("dataset_choice", None)
    choice = st.sidebar.radio("Data set", options, key="dataset_choice")
    ctx = get_context()
    if choice == UPLOADED_DATASET:
        s = st.session_state["uploaded_set"]
        rec = st.session_state.get("uploaded_record")
        _pixel_controls(s)
        tid = rec.sample_id if rec else "upload:session"
        pr = st.session_state.get("pix_row") if s.has_coordinates() else None
        pc = st.session_state.get("pix_col") if s.has_coordinates() else None
        set_context(ctx.with_(dataset="upload", sample_key=rec.sample_id if rec else None, tile_id=tid, channel=s.value_kind,
                              pixel_row=pr, pixel_col=pc, data_stage="Uploaded file (temporary, this computer only)"))  # fmt: skip
        _comparison_controls(tid if s.has_coordinates() else None)
        return s, {"sources": sources, "kind": "upload", "channel": "as uploaded"}
    idx = pilot_index()
    samples = sorted(idx["sample"].unique())
    if st.session_state.get("f_sample") not in samples:
        st.session_state.pop("f_sample", None)
    sample = st.sidebar.selectbox("Sample", samples, key="f_sample", format_func=_sample_label)
    regions = sorted(idx.loc[idx["sample"] == sample, "region"].unique(), key=_region_number)
    if st.session_state.get("f_region") not in regions:
        st.session_state.pop("f_region", None)
    region = st.sidebar.selectbox("Region of the filter", regions, key="f_region",
                                  format_func=lambda r: f"Region {_region_number(r)}")  # fmt: skip
    tiles = (
        idx[(idx["sample"] == sample) & (idx.region == region)]
        .drop_duplicates("source_sha256")
        .sort_values("tile")
    )
    labels = {
        r.source_sha256: f"Tile {r.tile.rsplit('_', 1)[-1]} · {STRATUM_LABELS.get(r.stratum, r.stratum)}"
        for r in tiles.itertuples()
    }
    if st.session_state.get("f_tile") not in labels:
        st.session_state.pop("f_tile", None)
    sha = st.sidebar.selectbox(
        "Camera tile (one instrument file)", list(labels), key="f_tile", format_func=labels.get
    )
    have = set(L.pilot_channels())
    channel_label = st.sidebar.selectbox(
        "What to show", [k for k, v in CHANNELS.items() if v in have], key="f_channel"
    )
    s = pilot_tile(sha, CHANNELS[channel_label])
    _pixel_controls(s)
    rec = registry().get(sample.split("_", 1)[0])
    set_context(ctx.with_(dataset="pilot", sample_key=rec.sample_id if rec else sample, tile_id=sha,
                          channel=CHANNELS[channel_label], pixel_row=int(st.session_state["pix_row"]),
                          pixel_col=int(st.session_state["pix_col"]),
                          data_stage="Silver (raw instrument measurement)"))  # fmt: skip
    _comparison_controls(sha)
    return s, {"sources": sources, "kind": "pilot", "sha": sha, "channel": CHANNELS[channel_label], "index": idx,
               "sample_record": rec}  # fmt: skip


def pixel_label(row, col) -> str:
    return pixel_name(row, col)
