"""Linked selection: one AnalysisContext in session state, updated by the sidebar, maps, tables and copilot.

All mutations of widget-backed keys happen in callbacks (before widgets are drawn), as Streamlit requires.
"""

from __future__ import annotations

import streamlit as st
from intelligence.scientific_context import AnalysisContext, SpectrumRef

CTX_KEY = "analysis_ctx"
PAGE_KEYS = {}  # filled by app.py: short name -> radio label


def get_context() -> AnalysisContext:
    return st.session_state.get(CTX_KEY) or AnalysisContext()


def set_context(ctx: AnalysisContext) -> None:
    st.session_state[CTX_KEY] = ctx


def update_context(**kw) -> AnalysisContext:
    ctx = get_context().with_(**kw)
    set_context(ctx)
    return ctx


# ---------------------------------------------------------------------------- callbacks
def select_pixel(row: int, col: int) -> None:
    st.session_state["pix_row"], st.session_state["pix_col"] = int(row), int(col)


def on_map_select(widget_key: str) -> None:
    """Plotly selection callback. A box drag sets the ROI; a click selects the pixel."""
    ev = st.session_state.get(widget_key)
    try:
        sel = ev["selection"]
    except (KeyError, TypeError):
        return
    boxes = sel.get("box") or []
    if boxes:
        b = boxes[0]
        xs, ys = b.get("x", []), b.get("y", [])
        if len(xs) >= 2 and len(ys) >= 2:
            c0, c1 = sorted(int(round(float(v))) for v in xs[:2])
            r0, r1 = sorted(int(round(float(v))) for v in ys[:2])
            set_roi(r0, r1, c0, c1)
            return
    pts = sel.get("points") or []
    if pts:
        p = pts[0]
        x, y = p.get("x"), p.get("y")
        if x is not None and y is not None:
            select_pixel(int(round(float(y))), int(round(float(x))))


def set_roi(r0: int, r1: int, c0: int, c1: int) -> None:
    st.session_state["roi_rows"] = (max(0, min(r0, r1)), max(r0, r1))
    st.session_state["roi_cols"] = (max(0, min(c0, c1)), max(c0, c1))


def select_and_go(row: int, col: int, page: str) -> None:
    select_pixel(row, col)
    go_to(page)


def open_tile(
    tile_id: str, row: int | None = None, col: int | None = None, page: str | None = None
) -> None:
    """Point the sidebar at a tile of the local slice (and optionally a pixel / page)."""
    from components.filters import REAL_DATASET, pilot_index

    idx = pilot_index()
    hit = idx[idx.source_sha256 == tile_id]
    if not len(hit):
        st.session_state["nav_message"] = (
            "That tile is not in the local slice, so it cannot be opened here."
        )
        return
    r = hit.iloc[0]
    st.session_state["dataset_choice"] = REAL_DATASET
    st.session_state["f_sample"], st.session_state["f_region"], st.session_state["f_tile"] = (
        r["sample"],
        r["region"],
        tile_id,
    )
    if row is not None:
        select_pixel(row, col)
    if page:
        go_to(page)


def go_to(page: str) -> None:
    label = PAGE_KEYS.get(page, page)
    st.session_state["page"] = label


def add_comparison(ref: SpectrumRef) -> None:
    ctx = get_context()
    if ref not in ctx.comparison:
        set_context(ctx.with_(comparison=(*ctx.comparison, ref)[-6:]))


def clear_comparison() -> None:
    set_context(get_context().with_(comparison=()))


def run_action(action: dict) -> None:
    t = action.get("type")
    if t == "open_pixel":
        open_tile(action["tile_id"], action["row"], action["col"], page="spatial")
    elif t == "open_tile":
        open_tile(action["tile_id"], page="spatial")
    elif t == "open_page":
        go_to(action["page"])
