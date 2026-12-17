"""Checks applied to every answer text before it is shown (deterministic templates AND any model wording).

Rejects: numbers absent from the computed evidence, polymer names absent from the evidence, confidence /
probability claims, particle counts, and anything that looks like code or markup.
"""

from __future__ import annotations

import re

from intelligence.evidence_builder import Evidence

POLYMER_TERMS = re.compile(r"\b(polyethylene|polypropylene|polystyrene|polyester|nylon|polyamide|pvc|pet|pmma|ptfe|teflon|"
                           r"polycarbonate|polyurethane|hdpe|ldpe)\b", re.I)  # fmt: skip
CONFIDENCE = re.compile(r"\b\d+(\.\d+)?\s*%\s*(confiden|certain|likel|probab|sure)|\bprobability (of|that)\b|"
                        r"\b(i am|we are|it is) (\d+% )?(confident|certain)\b", re.I)  # fmt: skip
PARTICLES = re.compile(r"\b\d[\d,]*\s+(micro)?particles?\b(?! segmentation)", re.I)
CODE = re.compile(r"```|<script|<iframe|\bimport os\b|subprocess|rm -rf|\beval\(|\bexec\(", re.I)
NUM = re.compile(r"\d+(?:[.,]\d+)*")


def _norm(n: str) -> str:
    return (
        n.replace(",", "").rstrip("0").rstrip(".")
        if "." in n.replace(",", "")
        else n.replace(",", "")
    )


def check(text: str, evidence: list[Evidence], question: str = "") -> tuple[bool, list[str]]:
    problems = []
    ev_blob = " ".join(e.answer + " " + " ".join(str(r) for r in e.rows) + " " + " ".join(e.caveats)
                       + " " + " ".join(c.get("excerpt", "") for c in e.citations) for e in evidence)  # fmt: skip
    allowed = {_norm(n) for e in evidence for n in e.numbers()} | {
        _norm(n) for n in NUM.findall(question)
    }
    allowed |= {str(i) for i in range(0, 11)}  # list markers / small ordinals
    for n in NUM.findall(text):
        if _norm(n) not in allowed:
            problems.append(f"number {n} is not in the computed evidence")
    ev_polymers = {m.lower() for m in POLYMER_TERMS.findall(ev_blob + " " + question)}
    for m in POLYMER_TERMS.findall(text):
        if m.lower() not in ev_polymers:
            problems.append(f"polymer term '{m}' is not supported by evidence")
    if CONFIDENCE.search(text) and not CONFIDENCE.search(ev_blob):
        problems.append("confidence/probability claim")
    if PARTICLES.search(text) and not PARTICLES.search(ev_blob):
        problems.append("particle count claim")
    if CODE.search(text):
        problems.append("code or markup in answer")
    return (not problems), sorted(set(problems))
