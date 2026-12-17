"""Researcher annotations and validation decisions, stored apart from the scientific records.

Append-only JSON Lines: every save adds a record (who, when, what); nothing is edited or deleted, so the
full review history is kept. The particle dataset itself is never modified.

Location: FTIR_WORKSPACE_DIR, else <repository>/data/workspace (git-ignored, on this computer).
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

REVIEW_STATUSES = ["Not reviewed", "Confirmed", "Disputed", "Needs re-measurement"]


def workspace_dir() -> Path:
    env = os.environ.get("FTIR_WORKSPACE_DIR")
    d = Path(env) if env else Path(__file__).resolve().parents[2] / "data" / "workspace"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _reviews_file() -> Path:
    return workspace_dir() / "particle_reviews.jsonl"


def add_review(particle: str, status: str, note: str, author: str) -> dict:
    if status not in REVIEW_STATUSES:
        raise ValueError(f"unknown review status: {status}")
    author = author.strip()
    if not author:
        raise ValueError("a reviewer name is required")
    rec = {"particle": particle, "status": status, "note": note.strip(), "author": author,
           "recorded_at": datetime.now(UTC).isoformat(timespec="seconds")}  # fmt: skip
    with _reviews_file().open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def reviews(particle: str | None = None) -> pd.DataFrame:
    p = _reviews_file()
    cols = ["particle", "status", "note", "author", "recorded_at"]
    if not p.exists():
        return pd.DataFrame(columns=cols)
    rows = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue  # a partially written line is ignored, never repaired in place
    df = pd.DataFrame(rows, columns=cols)
    if particle is not None:
        df = df[df["particle"] == particle]
    # newest first; file order is the true order (append-only)
    return df.iloc[::-1].reset_index(drop=True)


def current_status(particle: str) -> str:
    r = reviews(particle)
    return str(r.iloc[0]["status"]) if len(r) else "Not reviewed"
