"""Reference library: provenance-carrying references, validation, versioning, grid alignment.

PRODUCTION CATALOG IS EMPTY until the laboratory approves a reference collection (Phase 4 Q7).
`ReferenceLibrary.approved_for_identification` must be True before any decision can be
reported as a material *candidate*; otherwise matching still runs for engineering purposes
but decisions are capped (see unknown_detection).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

import numpy as np

from ..gold.grid_alignment import harmonize

CATEGORIES = ("polymer", "nonplastic")
MODES = ("absorbance", "transmittance", "reflectance")


class ReferenceError(ValueError):
    def __init__(self, ref_id: str, code: str, detail: str = ""):
        super().__init__(f"{ref_id}: {code} {detail}".strip())
        self.ref_id, self.code = ref_id, code


@dataclass(frozen=True)
class Reference:
    ref_id: str
    material: str
    category: str  # "polymer" | "nonplastic"
    wavenumbers: np.ndarray
    intensities: np.ndarray
    mode: str  # "absorbance" | "transmittance" | "reflectance"
    technique: str  # e.g. "transmission-FPA", "ATR"
    source: str
    license: str
    instrument: str = ""
    resolution_cm1: float | None = None
    processing_history: tuple[str, ...] = ()
    is_test_fixture: bool = False
    meta: dict = field(default_factory=dict, compare=False)

    @property
    def checksum(self) -> str:
        h = hashlib.sha256()
        h.update(np.asarray(self.wavenumbers, dtype="<f8").tobytes())
        h.update(np.asarray(self.intensities, dtype="<f8").tobytes())
        h.update(
            f"{self.ref_id}|{self.material}|{self.category}|{self.mode}|{self.technique}".encode()
        )
        return h.hexdigest()


def validate_reference(r: Reference) -> None:
    """Raise ReferenceError with a stable code on the first problem found."""
    if not r.ref_id:
        raise ReferenceError("?", "MISSING_ID")
    if not r.material or not r.material.strip():
        raise ReferenceError(r.ref_id, "MISSING_LABEL")
    if r.category not in CATEGORIES:
        raise ReferenceError(r.ref_id, "INVALID_CATEGORY", r.category)
    if r.mode not in MODES:
        raise ReferenceError(r.ref_id, "INVALID_MODE", r.mode)
    if not r.source or not r.license or not r.technique:
        raise ReferenceError(
            r.ref_id, "INVALID_SOURCE_METADATA", "source, license and technique are required"
        )
    x, y = np.asarray(r.wavenumbers, float), np.asarray(r.intensities, float)
    if x.size == 0 or y.size == 0:
        raise ReferenceError(r.ref_id, "EMPTY_SPECTRUM")
    if x.ndim != 1 or x.shape != y.shape:
        raise ReferenceError(r.ref_id, "INCONSISTENT_DIMENSIONS", f"{x.shape} vs {y.shape}")
    if not (np.isfinite(x).all() and np.isfinite(y).all()):
        raise ReferenceError(r.ref_id, "NONFINITE_VALUES")
    if np.unique(x).size != x.size:
        raise ReferenceError(r.ref_id, "DUPLICATE_AXIS")
    d = np.diff(x)
    if not (np.all(d > 0) or np.all(d < 0)):
        raise ReferenceError(r.ref_id, "NONMONOTONIC_AXIS")


class ReferenceLibrary:
    def __init__(self, refs: list[Reference], name: str, approved_for_identification: bool = False):
        ids = [r.ref_id for r in refs]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate ref_id in library")
        for r in refs:
            validate_reference(r)
        if approved_for_identification and any(r.is_test_fixture for r in refs):
            raise ValueError(
                "a library containing test fixtures cannot be approved for identification"
            )
        self.refs = sorted(refs, key=lambda r: r.ref_id)  # deterministic order
        self.name = name
        self.approved_for_identification = approved_for_identification

    @property
    def version(self) -> str:
        h = hashlib.sha256(self.name.encode())
        for r in self.refs:
            h.update(r.checksum.encode())
        return h.hexdigest()[:16]

    def __len__(self) -> int:
        return len(self.refs)

    def manifest(self) -> list[dict]:
        return [{"ref_id": r.ref_id, "material": r.material, "category": r.category, "mode": r.mode,
                 "technique": r.technique, "instrument": r.instrument, "source": r.source,
                 "license": r.license, "resolution_cm1": r.resolution_cm1,
                 "wn_min": float(np.min(r.wavenumbers)), "wn_max": float(np.max(r.wavenumbers)),
                 "n_points": int(len(r.wavenumbers)), "processing_history": list(r.processing_history),
                 "checksum": r.checksum, "is_test_fixture": r.is_test_fixture,
                 "library": self.name, "library_version": self.version} for r in self.refs]  # fmt: skip

    def aligned_matrix(self, query_axis: np.ndarray, mode: str, mask: np.ndarray,
                       min_overlap_points: int, require_same_mode: bool = True):  # fmt: skip
        """Align references onto the query grid WITHOUT extrapolation.

        Returns (matrix R x P with NaN outside each reference's coverage, kept refs, rejected
        [(ref_id, code)]). References whose mode differs, or whose valid overlap with the
        unmasked query grid is < min_overlap_points, are rejected (never silently compared).
        """
        q = np.asarray(query_axis, float)
        rows, kept, rejected = [], [], []
        for r in self.refs:
            if require_same_mode and r.mode != mode:
                rejected.append((r.ref_id, "INCOMPATIBLE_MODE"))
                continue
            lo, hi = float(np.min(r.wavenumbers)), float(np.max(r.wavenumbers))
            inside = (q >= lo) & (q <= hi)
            if (inside & mask).sum() < min_overlap_points:
                rejected.append((r.ref_id, "INSUFFICIENT_OVERLAP"))
                continue
            row = np.full(q.shape, np.nan)
            row[inside] = harmonize(r.intensities, r.wavenumbers, q[inside])[
                0
            ]  # raises on extrapolation
            rows.append(row)
            kept.append(r)
        mat = np.vstack(rows) if rows else np.empty((0, q.size))
        return mat, kept, rejected


def production_library() -> ReferenceLibrary:
    """The approved production catalog. EMPTY: no lab-approved references exist yet (Q7)."""
    return ReferenceLibrary(
        [], name="production-unapproved-empty", approved_for_identification=False
    )
