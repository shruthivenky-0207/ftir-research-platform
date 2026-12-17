"""Render a copilot Evidence card: answer, scope, calculation, source, method, caveats, table, citations, actions."""

from __future__ import annotations

import pandas as pd
import streamlit as st
from intelligence.evidence_builder import Evidence

from .linked_selection import run_action

STATUS = {"ok": ("#3f6620", "Answered from data"), "needs_context": ("#9a6414", "Needs a selection"),
          "unsupported": ("#6d4c9f", "Not supported by the evidence"), "not_available": ("#5e6e72", "Not available"),
          "error": ("#9b1c14", "Tool error")}  # fmt: skip


def render_evidence(e: Evidence, key: str) -> None:
    c, label = STATUS.get(e.status, ("#5e6e72", e.status))
    st.markdown(f'<span class="scope" style="background:{c}">{label}</span> '
                f'<span class="scope" style="background:#33474c">tool: {e.tool}</span>', unsafe_allow_html=True)  # fmt: skip
    with st.expander("Evidence: scope, calculation, sources and caveats", expanded=False):
        for name, val in (
            ("Scope", e.scope),
            ("Calculation", e.calculation),
            ("Units", e.units),
            ("Method", e.method),
        ):
            if val:
                st.markdown(f"**{name}:** {val}")
        if e.sources:
            st.markdown("**Sources:** " + "; ".join(f"`{s}`" for s in e.sources))
        for cv in e.caveats:
            st.markdown(f"{cv}")
        if e.rows:
            st.dataframe(pd.DataFrame(e.rows).astype(str), hide_index=True, width="stretch")
        for ci in e.citations:
            st.markdown(f"**{ci['file']}** § “{ci['heading']}” (lines {ci['lines']})")
            st.markdown(f"> {ci['excerpt']}")
    if e.actions:
        cols = st.columns(min(len(e.actions), 3))
        for i, (col, a) in enumerate(zip(cols, e.actions[:3], strict=False)):
            col.button(a["label"], key=f"{key}_act_{i}", on_click=run_action, args=(a,))
