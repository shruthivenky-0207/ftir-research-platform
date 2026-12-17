"""Research Copilot UI: active-context bar, question box, suggested questions, evidence-backed answers."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import streamlit as st
from copilot.assistant import DETERMINISTIC, Response, answer
from copilot.local_llm import LocalLLM
from copilot.tool_registry import SUGGESTED, ToolContext
from intelligence.metric_registry import DEFINITIONS, REGISTRY_VERSION

from .evidence_panel import render_evidence
from .linked_selection import get_context

HISTORY = "copilot_history"
QUICK = ["What is this sample?", "Why was this pixel flagged?", "How many spectra failed quality checks?",
         "Which tile has the most QC warnings?", "What does this calculated percentage mean?",
         "Can this sample be used for polymer identification?"]  # fmt: skip


def tool_context() -> ToolContext:
    return ToolContext(
        get_context(), st.session_state.get("uploaded_set"), st.session_state.get("uploaded_record")
    )


def _llm() -> LocalLLM | None:
    if not st.session_state.get("use_local_llm", True):
        return None
    if "llm_probe" not in st.session_state:  # probe the loopback address once per session
        m = LocalLLM()
        st.session_state["llm_probe"] = m.select()
    model = st.session_state["llm_probe"]
    return LocalLLM(model=model) if model else None


def ask(question: str) -> None:
    hist = st.session_state.setdefault(HISTORY, [])
    last = next((r.last_metric for r in reversed(hist) if r.last_metric), None)
    hist.append(answer(question, tool_context(), _llm(), last))
    del hist[:-30]


def _submit(key: str) -> None:
    q = st.session_state.get(key, "")
    if q.strip():
        ask(q)
    st.session_state[key] = ""


def context_bar() -> None:
    chips = " ".join(
        f'<span class="ctxchip"><b>{k}</b> {v}</span>' for k, v in get_context().summary()
    )
    st.markdown(f'<div class="ctxbar">Active context: {chips}</div>', unsafe_allow_html=True)


def mode_line() -> str:
    model = st.session_state.get("llm_probe")
    if model and st.session_state.get("use_local_llm", True):
        return f"Mode: local language model **{model}** (on this computer) rewording verified tool results; numbers come only from tools."
    return f"Mode: **{DETERMINISTIC}**. No local language model is running (Ollama is not installed); answers are built from computed evidence."


def render_response(r: Response, key: str) -> None:
    with st.chat_message("user"):
        st.markdown(r.question)
    with st.chat_message("assistant", avatar="🔬"):
        st.markdown(r.text)
        for i, e in enumerate(r.evidence):
            render_evidence(e, f"{key}_{i}")
        st.caption(f"{r.mode} · intent `{r.intent}` · {r.seconds * 1000:.0f} ms"
                   + (f" · validator: {'; '.join(r.validator_notes)}" if r.validator_notes else ""))  # fmt: skip


def panel(key: str, compact: bool = False) -> None:
    _llm()
    context_bar()
    st.caption(mode_line())
    cols = st.columns(3)
    for i, q in enumerate(QUICK if compact else QUICK):
        cols[i % 3].button(q, key=f"{key}_q{i}", on_click=ask, args=(q,), width="stretch")
    st.text_input("Ask a question about the current selection", key=f"{key}_input", on_change=_submit, args=(f"{key}_input",),
                  placeholder="e.g. Why was this pixel flagged?  ·  press Enter to ask")  # fmt: skip
    hist = st.session_state.get(HISTORY, [])
    shown = hist[-2:] if compact else hist[-12:]
    for j, r in enumerate(reversed(shown)):
        render_response(r, f"{key}_h{len(hist) - j}")
    if hist and not compact:
        follow = hist[-1].follow_ups()
        st.markdown("**Suggested follow-ups**")
        fc = st.columns(len(follow))
        for i, f in enumerate(follow):
            fc[i].button(f, key=f"{key}_f{i}", on_click=ask, args=(f,), width="stretch")


def summary_export(hist: list[Response]) -> dict:
    used = sorted({e.metric.metric_id for r in hist for e in r.evidence if e.metric})
    return {"generated_utc": datetime.now(UTC).isoformat(timespec="seconds"), "tool": "FTIR Research Intelligence (local)",
            "context": get_context().to_dict(), "metric_registry_version": REGISTRY_VERSION,
            "metric_definitions": {m: {"name": DEFINITIONS[m].name, "formula": DEFINITIONS[m].formula, "status": DEFINITIONS[m].status}
                                   for m in used},
            "conversation": [{"question": r.question, "intent": r.intent, "mode": r.mode, "answer": r.text,
                              "evidence": [e.to_dict() for e in r.evidence]} for r in hist],
            "disclaimer": "Exploratory, local analysis. QC thresholds and preprocessing are not laboratory-approved; no polymer identification."}  # fmt: skip


def full_page() -> None:
    st.header("FTIR Research Copilot")
    st.markdown('<div class="page-intro">Ask about the sample, tile and pixel you have selected. Every answer is computed by a '
                "fixed list of trusted Python tools on the data stored on this computer, and shows its scope, calculation, "
                "sources and caveats. It never identifies polymers, counts particles or reports confidence, because the "
                "evidence for that does not exist yet.</div>", unsafe_allow_html=True)  # fmt: skip
    st.toggle("Use a local language model for wording if one is running on this computer (never downloads, never uses the internet)",
              key="use_local_llm", value=True)  # fmt: skip
    panel("cp_full")
    with st.expander("All supported questions"):
        cols = st.columns(2)
        for i, q in enumerate(SUGGESTED):
            cols[i % 2].button(q, key=f"cp_all_{i}", on_click=ask, args=(q,), width="stretch")
    hist = st.session_state.get(HISTORY, [])
    if hist:
        doc = summary_export(hist)
        c1, c2 = st.columns(2)
        c1.download_button("Download research summary (JSON, with scope, sources and definitions)",
                           json.dumps(doc, indent=2, default=str).encode(), file_name="ftir_research_summary.json",
                           mime="application/json")  # fmt: skip
        c2.button("Clear the conversation", on_click=lambda: st.session_state.pop(HISTORY, None))
