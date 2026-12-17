"""SpectralSet: one in-memory container for spectra + metadata + provenance (no Streamlit, no cloud).

Every set declares:
  provenance   VERIFIED_REAL | REAL_PENDING_QC | SYNTHETIC_FIXTURE
  value_kind   absorbance | transmittance | single_channel | unknown
  processing   raw instrument measurement | processed derivative
Arrays are stored read-only so no view can modify measured values.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

PROVENANCE = {
    "VERIFIED_REAL": "Verified real laboratory data",
    "REAL_PENDING_QC": "Real laboratory data, pending QC verification",
    "SYNTHETIC_FIXTURE": "Synthetic demonstration fixture (NOT laboratory data)",
}
VALUE_KINDS = {
    "absorbance": "Absorbance (absorbance units)",
    "transmittance": "Transmittance (share of light passing through)",
    "single_channel": "Light intensity (instrument units)",
    "unknown": "Intensity (measurement type unknown)",
}
PROCESSING = ("raw instrument measurement", "processed derivative")


@dataclass
class SpectralSet:
    name: str
    axis: np.ndarray  # (p,) wavenumbers, cm^-1, in the order recorded
    spectra: np.ndarray  # (n, p)
    meta: (
        pd.DataFrame
    )  # one row per spectrum; columns vary (spectrum_id, sample, tile, pixel_row...)
    provenance: str
    value_kind: str
    processing: str = "raw instrument measurement"
    source_description: str = ""
    notes: list[str] = field(default_factory=list)
    total_available: int | None = None  # population size when this set is a sample

    def __post_init__(self):
        if self.provenance not in PROVENANCE:
            raise ValueError(f"unknown provenance {self.provenance}")
        if self.value_kind not in VALUE_KINDS:
            raise ValueError(f"unknown value kind {self.value_kind}")
        if self.processing not in PROCESSING:
            raise ValueError(f"unknown processing {self.processing}")
        self.axis = np.asarray(self.axis, dtype=np.float64)
        self.spectra = np.asarray(self.spectra)
        if self.spectra.ndim != 2 or self.spectra.shape[1] != self.axis.size:
            raise ValueError(
                f"spectra shape {self.spectra.shape} does not match axis {self.axis.size}"
            )
        if len(self.meta) != self.spectra.shape[0]:
            raise ValueError("meta rows must match spectra rows")
        self.axis.setflags(write=False)
        self.spectra.setflags(write=False)

    @property
    def n(self) -> int:
        return int(self.spectra.shape[0])

    @property
    def y_label(self) -> str:
        return VALUE_KINDS[self.value_kind]

    @property
    def provenance_label(self) -> str:
        return PROVENANCE[self.provenance]

    @property
    def is_synthetic(self) -> bool:
        return self.provenance == "SYNTHETIC_FIXTURE"

    def has_coordinates(self) -> bool:
        return {"pixel_row", "pixel_col", "tile"} <= set(self.meta.columns) and self.meta[
            ["pixel_row", "pixel_col"]
        ].notna().all().all()

    def axis_summary(self) -> dict:
        return {"min_cm1": float(self.axis.min()), "max_cm1": float(self.axis.max()),
                "n_points": int(self.axis.size),
                "spacing_cm1": float(np.median(np.abs(np.diff(self.axis)))) if self.axis.size > 1 else None,
                "order": "descending" if self.axis[0] > self.axis[-1] else "ascending"}  # fmt: skip

    def subset(self, mask) -> SpectralSet:
        mask = np.asarray(mask)
        return SpectralSet(self.name, self.axis.copy(), np.array(self.spectra[mask]),
                           self.meta[mask].reset_index(drop=True), self.provenance, self.value_kind,
                           self.processing, self.source_description, list(self.notes),
                           self.total_available)  # fmt: skip


def value_at(s: SpectralSet, wavenumber: float) -> tuple[np.ndarray, float]:
    """Measured value at the grid point nearest to `wavenumber` (no interpolation)."""
    j = int(np.argmin(np.abs(s.axis - wavenumber)))
    return np.asarray(s.spectra[:, j], dtype=np.float64), float(s.axis[j])


def mean_over(s: SpectralSet, lo: float, hi: float) -> np.ndarray:
    m = (s.axis >= min(lo, hi)) & (s.axis <= max(lo, hi))
    if not m.any():
        return np.full(s.n, np.nan)
    with np.errstate(all="ignore"):
        return np.nanmean(np.asarray(s.spectra[:, m], dtype=np.float64), axis=1)
