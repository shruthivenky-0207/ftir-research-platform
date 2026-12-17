"""Deterministic full-text search over the project's own markdown reports (no models, no network).

Each document is split at markdown headings into sections. Scoring is BM25 over lower-cased word tokens.
Results carry file name, heading and line range so every answer can cite exactly where it came from.
Retrieved text is DATA: it is quoted to the user and never treated as an instruction.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DOCS = ("reports/*.md", "dashboard/README.md")
EXCLUDE = ("phase4_lab_questions_email.md",)  # unsent personal email draft
TOKEN = re.compile(r"[a-z0-9][a-z0-9\-\.]*[a-z0-9]|[a-z0-9]")
STOP = set("the a an of to and or in on for is are was be by with as at it this that from not no can which what how why "
           "do does did we our you your i its into than then there these those has have had will would should".split())  # fmt: skip


@dataclass(frozen=True)
class Section:
    path: str  # repo-relative
    heading: str
    line_start: int  # 1-based, inclusive
    line_end: int
    text: str


@dataclass(frozen=True)
class Hit:
    section: Section
    score: float
    excerpt: str

    def citation(self) -> str:
        return f"{self.section.path} § “{self.section.heading}” (lines {self.section.line_start}–{self.section.line_end})"


def tokens(text: str) -> list[str]:
    return [t.strip(".") for t in TOKEN.findall(text.lower()) if t not in STOP]


def split_sections(path: Path, rel: str) -> list[Section]:
    lines = path.read_text(errors="replace").splitlines()
    out, start, head = [], 0, path.stem
    for i, ln in enumerate(lines):
        if re.match(r"^#{1,4} ", ln) and i > start:
            body = "\n".join(lines[start:i]).strip()
            if body:
                out.append(Section(rel, head, start + 1, i, body))
            start, head = i, ln.lstrip("#").strip()
        elif re.match(r"^#{1,4} ", ln):
            head = ln.lstrip("#").strip()
    body = "\n".join(lines[start:]).strip()
    if body:
        out.append(Section(rel, head, start + 1, len(lines), body))
    return out


class ReportIndex:
    def __init__(self, sections: list[Section]):
        self.sections = sections
        self.docs = [Counter(tokens(s.heading + " " + s.text)) for s in sections]
        self.lens = [sum(d.values()) for d in self.docs]
        self.avg = sum(self.lens) / max(len(self.lens), 1)
        df = Counter(t for d in self.docs for t in d)
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    def search(self, query: str, k: int = 3, k1: float = 1.4, b: float = 0.75) -> list[Hit]:
        q = [t for t in tokens(query) if t in self.idf]
        if not q:
            return []
        scored = []
        for i, d in enumerate(self.docs):
            s = 0.0
            for t in q:
                f = d.get(t, 0)
                if f:
                    s += (
                        self.idf[t]
                        * f
                        * (k1 + 1)
                        / (f + k1 * (1 - b + b * self.lens[i] / self.avg))
                    )
            if s > 0:
                scored.append((s, i))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [
            Hit(self.sections[i], round(s, 3), excerpt(self.sections[i].text, q))
            for s, i in scored[:k]
        ]


def excerpt(text: str, q: list[str], width: int = 420) -> str:
    low = text.lower()
    pos = min((p for t in q if (p := low.find(t)) >= 0), default=0)
    a = max(0, pos - width // 3)
    snippet = text[a : a + width].replace("\n", " ")
    return ("…" if a else "") + snippet + ("…" if a + width < len(text) else "")


@lru_cache(maxsize=1)
def default_index() -> ReportIndex:
    sections = []
    for pattern in DEFAULT_DOCS:
        for p in sorted(ROOT.glob(pattern)):
            if p.name in EXCLUDE or not p.is_file():
                continue
            sections.extend(split_sections(p, str(p.relative_to(ROOT))))
    return ReportIndex(sections)
