"""Display helpers: provenance badge, metric rows, notices (plain language)."""

from __future__ import annotations

import streamlit as st

from .theme import cards, pill

EXPLORATORY_WARNING = (
    "Exploratory thresholds do not represent laboratory-approved preprocessing decisions."
)
_PROV_STYLE = {
    "VERIFIED_REAL": ("#4f7a28", "✅"),
    "REAL_PENDING_QC": ("#c98a1b", "🧪"),
    "SYNTHETIC_FIXTURE": ("#b42318", "⚠️"),
}


def provenance_badge(s, where=st) -> None:
    colour, icon = _PROV_STYLE[s.provenance]
    kind = (
        "Raw instrument measurement"
        if s.processing.startswith("raw")
        else "Processed (derived) values"
    )
    html = (f"<div style='background:white;border-radius:12px;padding:0.6rem 0.9rem;border-left:6px solid {colour};"
            f"box-shadow:0 2px 10px rgba(20,42,48,0);margin-bottom:0.6rem'>{icon} "
            f"{pill(s.provenance_label, colour)}{pill(kind, '#1f6f8b')}{pill(s.y_label, '#2a8c82')}"
            + ("<br><b>This is NOT laboratory data.</b>" if s.is_synthetic else "") + "</div>")  # fmt: skip
    where.markdown(html, unsafe_allow_html=True)


def metric_row(items: dict, cols: int | None = None) -> None:
    items = [(k, v) for k, v in items.items() if v is not None]
    if items:
        cards([(k, v) for k, v in items], per_row=cols or min(len(items), 4))


def sampling_note(shown: int, total: int | None, what: str = "spectra") -> None:
    if total and shown < total:
        st.caption(
            f"Showing {shown:,} of {total:,} {what} (a smaller sample, chosen to keep the page fast)."
        )
    else:
        st.caption(f"Showing {shown:,} {what}.")
