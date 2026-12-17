"""Metric cards backed by the Metric Registry, each with an 'Explain calculation' popover."""

from __future__ import annotations

import streamlit as st
from intelligence.metric_registry import MetricResult, explain

from .ui import present

SCOPE_BADGE = {"FULL_SILVER": ("#0e7490", "Full dataset"), "LOCAL_SLICE": ("#7c3aed", "Selected subset"),
               "SAMPLE": ("#23716a", "One sample"), "TILE": ("#9a6414", "One tile"), "SPECTRUM": ("#a8285a", "One spectrum"),
               "TRIAL_GOLD": ("#b45309", "Preliminary results"), "UPLOAD": ("#4a5a5e", "Uploaded file"),
               "SYNTHETIC": ("#9b1c14", "Synthetic — not lab data")}  # fmt: skip


def explanation_block(r: MetricResult, where=st) -> None:
    for k, v in explain(r).items():
        where.markdown(f"**{k}.** {present(str(v))}")


def metric_card(
    r: MetricResult, hint: str = "", accent: str = "#1f6f8b", where=None, key: str = ""
) -> None:
    where = where or st
    colour, scope = SCOPE_BADGE[r.scope.kind]
    where.markdown(f'<div class="card" style="--accent:{accent}"><div class="label">{r.definition.name}</div>'
                   f'<div class="value">{r.formatted()}</div><div class="hint">{hint}</div>'
                   f'<span class="scope" style="background:{colour}">{scope}</span></div>', unsafe_allow_html=True)  # fmt: skip
    with where.popover("Method"):
        explanation_block(r)


def metric_cards(items: list[tuple], per_row: int = 4) -> None:
    """items: (MetricResult, hint, accent)."""
    for start in range(0, len(items), per_row):
        cols = st.columns(per_row)
        for col, (r, hint, accent) in zip(cols, items[start : start + per_row], strict=False):
            metric_card(r, hint, accent, where=col)
        st.write("")
