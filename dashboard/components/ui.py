"""Interface modes and presentation vocabulary.

Modes
  Presentation  findings only: no technical controls, no instructional paragraphs, larger chart labels
  Research      interactive exploration (default)
  Technical     everything, including processing versions, run identifiers and storage details

Vocabulary
  Internal project terms (data-layer names, people, milestones) are translated to presentation terms
  by present(). Technical mode shows the original wording, so nothing is hidden from engineers.
"""

from __future__ import annotations

import re

import streamlit as st

MODES = ("Presentation", "Research", "Technical")
MODE_KEY = "ui_mode"

# Order matters: longest / most specific phrases first.
TERMS: list[tuple[str, str]] = [
    (r"Gavin's dashboard rules and defaults", "Standard classification criteria"),
    (r"Gavin's default filters", "the standard classification criteria"),
    (r"Gavin's dashboard rules", "the particle identification criteria"),
    (
        r"Gavin's (?:rules|formulas|QC rules|thresholds|sample summary|locations table)",
        "the standard criteria",
    ),
    (r"Gavin's released dataset", "the published particle dataset"),
    (r"Particles, with Gavin's rules", "Particle Analysis"),
    (r"(?:the )?[Ff]ull Silver dataset", "the full Processed Spectral Dataset"),
    (r"[Ll]ocal (?:36-tile )?(?:Silver )?slice(?: on this computer)?", "Selected Spectral Dataset"),
    (r"[Tt]rial Gold(?: pilot)?", "Preliminary Classification Results"),
    (r"Gold layer", "Particle Analysis Dataset"),
    (r"Silver layer", "Processed Spectral Dataset"),
    (r"Bronze layer", "Original Instrument Records"),
    (r"(?:historical )?Phase 4 measurement", "Dataset Quality Assessment"),
    (r"\bPhase 4\b", "Dataset Quality Assessment"),
    (r"new Bronze samples", "newly processed samples"),
    (r"in Silver\b", "in the Processed Spectral Dataset"),
    (r"\bSilver\b", "Processed Spectral Dataset"),
    (r"\bBronze\b", "Original Instrument Records"),
    (r"\bGold\b", "Particle Analysis Dataset"),
    (r"[Bb]elow-zero dips", "negative absorbance"),
    (r"[Cc]amera tile", "imaging tile"),
]
_COMPILED = [(re.compile(p), r) for p, r in TERMS]


def mode() -> str:
    m = st.session_state.get(MODE_KEY, "Research")
    return m if m in MODES else "Research"


def is_presentation() -> bool:
    return mode() == "Presentation"


def is_technical() -> bool:
    return mode() == "Technical"


def present(text: str) -> str:
    """Translate internal wording to presentation wording (identity in Technical mode)."""
    if not isinstance(text, str) or is_technical():
        return text
    for rx, rep in _COMPILED:
        text = rx.sub(rep, text)
    return text


def technical_note(text: str, where=None) -> None:
    """Engineering detail (run identifiers, versions, storage paths): shown only in Technical mode."""
    if is_technical():
        (where or st).caption(text)


_TEXT_FIRST_ARG = ("markdown", "caption", "header", "subheader", "title", "info", "warning", "success", "error",
                   "expander", "popover", "toast", "write")  # fmt: skip


def _translate_figure(fig) -> None:
    try:
        lay = fig.layout
        if lay.title and lay.title.text:
            lay.title.text = present(lay.title.text)
        for ax in ("xaxis", "yaxis"):
            a = getattr(lay, ax, None)
            if a is not None and a.title and a.title.text:
                a.title.text = present(a.title.text)
    except (AttributeError, TypeError, ValueError):  # a non-plotly figure passes through unchanged
        return


def install_vocabulary() -> None:
    """Route visible text through present() (once per process). Technical mode shows original wording."""
    from streamlit.delta_generator import DeltaGenerator

    if getattr(DeltaGenerator, "_ftir_vocab", False):
        return

    def wrap(orig):
        def inner(self, *args, **kw):
            if args and isinstance(args[0], str):
                args = (present(args[0]), *args[1:])
            for k in ("body", "label"):
                if isinstance(kw.get(k), str):
                    kw[k] = present(kw[k])
            return orig(self, *args, **kw)

        inner.__wrapped__ = orig
        return inner

    for name in _TEXT_FIRST_ARG:
        if hasattr(DeltaGenerator, name):
            setattr(DeltaGenerator, name, wrap(getattr(DeltaGenerator, name)))
    orig_tabs = DeltaGenerator.tabs
    DeltaGenerator.tabs = lambda self, tabs, *a, **k: orig_tabs(
        self, [present(t) for t in tabs], *a, **k
    )
    orig_plot = DeltaGenerator.plotly_chart

    def plot(self, fig, *a, **k):
        _translate_figure(fig)
        k.setdefault(
            "theme", None
        )  # use the platform chart template, not Streamlit's default theme
        return orig_plot(self, fig, *a, **k)

    DeltaGenerator.plotly_chart = plot
    DeltaGenerator._ftir_vocab = True
    main = st._main
    for name in (*_TEXT_FIRST_ARG, "tabs", "plotly_chart"):
        if name == "toast":
            continue
        if hasattr(st, name) and hasattr(DeltaGenerator, name):
            setattr(st, name, getattr(main, name))
    orig_toast = st.toast
    st.toast = lambda body, *a, **k: orig_toast(
        present(body) if isinstance(body, str) else body, *a, **k
    )
