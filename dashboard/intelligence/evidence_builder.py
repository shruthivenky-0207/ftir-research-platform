"""Evidence: the structured result of every Research Copilot tool (and of metric explanations)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .metric_registry import MetricResult

_UNSAFE = re.compile(r"[<>`\[\]\{\}\\|\x00-\x1f]")


def safe_text(value, limit: int = 160) -> str:
    """Render untrusted strings (file names, metadata, retrieved text) inert: no HTML/link/code markup, bounded length.

    Underscores and other identifier characters are kept so original identifiers stay exact (show them in code spans).
    """
    s = _UNSAFE.sub(" ", str(value))
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= limit else s[: limit - 1] + "…"


@dataclass
class Evidence:
    tool: str
    status: str  # ok | needs_context | unsupported | not_available | error
    answer: str  # direct answer (template text built from computed values only)
    scope: str | None = None
    calculation: str | None = None
    units: str | None = None
    method: str | None = None
    sources: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)
    follow_ups: list[str] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)  # small table of exact values
    actions: list[dict] = field(
        default_factory=list
    )  # navigation offers (open pixel / tile / page)
    metric: MetricResult | None = None
    citations: list[dict] = field(default_factory=list)  # {file, heading, lines, excerpt}

    def numbers(self) -> set[str]:
        """Every number that appears in the evidence (used to validate any model wording)."""
        blob = " ".join([self.answer, self.calculation or "", self.scope or "", " ".join(self.caveats),
                         " ".join(str(v) for r in self.rows for v in r.values()),
                         " ".join(c.get("excerpt", "") for c in self.citations)])  # fmt: skip
        if self.metric is not None:
            blob += " " + " ".join(str(v) for v in self.metric.to_dict().values())
        return set(re.findall(r"\d+(?:[.,]\d+)*", blob))

    def to_dict(self) -> dict:
        return {"tool": self.tool, "status": self.status, "answer": self.answer, "scope": self.scope,
                "calculation": self.calculation, "units": self.units, "method": self.method, "sources": self.sources,
                "caveats": self.caveats, "rows": self.rows[:20], "citations": self.citations,
                "metric": self.metric.to_dict() if self.metric else None}  # fmt: skip


def from_metric(tool: str, r: MetricResult, lead: str, caveats: list[str] | None = None,
                follow_ups: list[str] | None = None) -> Evidence:  # fmt: skip
    d = r.definition
    return Evidence(tool=tool, status="ok" if r.value is not None else "not_available",
                    answer=f"{lead} **{r.formatted()}**.", scope=f"{r.scope.label}. {r.scope.description}.",
                    calculation=f"{d.formula}  →  {r.substitution}", units=r.units, method=f"{d.name} ({d.status})",
                    sources=[r.scope.source, f"Metric registry {d.version}"],
                    caveats=list(d.limitations) + (caveats or []) + ([r.note] if r.note else []),
                    follow_ups=follow_ups or [], metric=r)  # fmt: skip
