"""FTIR Research Copilot orchestration.

question -> active context -> deterministic intent routing -> allowlisted tools (Python) -> Evidence
         -> [optional local model rewording, validated] -> Response with provenance.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from intelligence.evidence_builder import Evidence

from . import prompts, response_validator
from .intent_router import MAX_QUESTION, route
from .local_llm import LocalLLM
from .tool_registry import SUGGESTED, ToolContext, run_tool

DETERMINISTIC = "Deterministic research assistant (verified tools, no language model)"


@dataclass
class Response:
    question: str
    intent: str
    calls: list[tuple[str, dict]]
    evidence: list[Evidence]
    mode: str
    text: str
    validator_notes: list[str] = field(default_factory=list)
    seconds: float = 0.0
    context: dict = field(default_factory=dict)

    @property
    def last_metric(self) -> str | None:
        for e in reversed(self.evidence):
            if e.metric is not None:
                return e.metric.metric_id
        return None

    def follow_ups(self) -> list[str]:
        seen, out = set(), []
        for e in self.evidence:
            for f in e.follow_ups:
                if f not in seen and f != self.question:
                    seen.add(f)
                    out.append(f)
        return out[:4] or SUGGESTED[:4]


def answer(
    question: str, tc: ToolContext, llm: LocalLLM | None = None, last_metric: str | None = None
) -> Response:
    t0 = time.perf_counter()
    q = (question or "").strip()[:MAX_QUESTION]
    if not q:
        return Response(q, "empty", [], [], DETERMINISTIC, "Please type a question.")
    plan = route(q, last_metric)
    evidence = [run_tool(name, args, tc) for name, args in plan.calls]
    det_text = "\n\n".join(e.answer for e in evidence)
    ok, notes = response_validator.check(det_text, evidence, q)
    if not ok:  # should never happen: templates only use computed values
        det_text = "The computed answer did not pass the safety check, so it is withheld. Evidence tables are shown below."
    text, mode = det_text, DETERMINISTIC
    if llm is not None and all(e.status == "ok" for e in evidence) and llm.available():
        out = llm.chat(prompts.build(q, [e.to_dict() for e in evidence]))
        if out:
            good, llm_notes = response_validator.check(out, evidence, q)
            if good:
                text, mode = (
                    out.strip(),
                    f"Local language model ({llm.model}, on this computer) wording of verified tool results",
                )
            else:
                notes = [*notes, *(f"model wording rejected: {n}" for n in llm_notes)]
    return Response(
        q,
        plan.intent,
        plan.calls,
        evidence,
        mode,
        text,
        notes,
        time.perf_counter() - t0,
        tc.ctx.to_dict(),
    )
