"""Upstream particle background-subtraction compatibility layer (status-driven; never silent).

What Bronze evidence establishes about the lab's upstream subtraction (consumed by the dashboards):
  * scope: per segmented PARTICLE (object), not per pixel; one corrected spectrum per object
    (*/ftir_<n>.csv, one per row of *_subtraction_summary.csv; counts match in all 12 regions)
  * method gate: d_eq_um <= 55 -> 'pca_inpaint', d_eq_um > 55 -> 'flat_annular_mean'
    (prediction_descriptions.yaml: 'size-gated adaptive (inpainting <=55um, annular >55um)';
    261009 summary: small max 54.93 um, large min 55.19 um, 1353 + 48 objects, no exceptions)
  * CO2 window inpainted on every object (co2_inpainted = True)
  * axis: exactly the OPUS axis (max |delta| = 0.0 cm^-1) truncated to >= 1250 cm^-1 (866 / 882 points)

What it does NOT establish (generating code inaccessible): the particle mask -> FPA pixel registration,
annulus radii, 'flat' criterion, PCA basis / component count, prior-shift step, negative handling.
So in Silver v2:
  * no reference            -> status REFERENCE_UNAVAILABLE, corrected = NULL
  * reference axis mismatch -> status REFERENCE_INCOMPATIBLE, corrected = NULL
  * reference supplied      -> annular-mean subtraction computed with the SUPPLIED geometry, status
                               COMPUTED_UNVERIFIED (compat setting verified=False); kept separate from
                               the decoded spectrum, which is never modified.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .config import UpstreamSubtractionCompat

UNAVAILABLE = "REFERENCE_UNAVAILABLE"
INCOMPATIBLE = "REFERENCE_INCOMPATIBLE"
UNSUPPORTED = "METHOD_NOT_REPRODUCIBLE"
COMPUTED = "COMPUTED_UNVERIFIED"

UNAVAILABLE_DETAIL = (
    "no particle mask / background reference registered to this tile; upstream generating code "
    "(GavinM00re/microplastic-dashboard-v4, lab subtraction script) not accessible"
)


@dataclass(frozen=True)
class ParticleReference:
    """A particle mask on ONE tile's pixel grid plus the annulus geometry to use (supplied, not guessed)."""

    reference_id: str
    mask: (
        np.ndarray
    )  # (npy, npx) bool, True = particle pixels, recorded pixel_row/pixel_col orientation
    d_eq_um: float
    inner_px: int  # annulus starts this many pixels outside the particle (Chebyshev distance)
    outer_px: int  # and ends here (inclusive)
    axis: np.ndarray  # wavenumbers the mask/reference were defined on (cm^-1)


def _dilate(mask: np.ndarray, r: int) -> np.ndarray:
    out = mask.copy()
    R, C = mask.shape
    for dr in range(-r, r + 1):
        for dc in range(-r, r + 1):
            src = mask[max(0, -dr) : R - max(0, dr), max(0, -dc) : C - max(0, dc)]
            out[max(0, dr) : R - max(0, -dr), max(0, dc) : C - max(0, -dc)] |= src
    return out


def annulus(mask: np.ndarray, inner: int, outer: int) -> np.ndarray:
    return _dilate(mask, outer) & ~_dilate(mask, inner)


def method_for(d_eq_um: float, cfg: UpstreamSubtractionCompat) -> str:
    return cfg.small_method if d_eq_um <= cfg.size_gate_um else cfg.large_method


def subtract_tile(ab: np.ndarray, rows, cols, axis: np.ndarray, ref: ParticleReference | None,
                  cfg: UpstreamSubtractionCompat) -> dict:  # fmt: skip
    """Per-pixel subtraction result for one tile. Never modifies `ab`.

    Returns status (str), detail (str), reference_id, method, corrected (n, p_kept) float32 or None,
    kept_axis, background (p_kept,) or None, n_background_pixels.
    """
    base = {"reference_id": None, "method": None, "corrected": None, "background": None,
            "kept_axis": axis[axis >= cfg.axis_low_cm1], "n_background_pixels": 0}  # fmt: skip
    if ref is None:
        return {**base, "status": UNAVAILABLE, "detail": UNAVAILABLE_DETAIL}
    base["reference_id"] = ref.reference_id
    if ref.axis.shape != axis.shape or not np.array_equal(ref.axis, axis):
        return {**base, "status": INCOMPATIBLE, "detail": "reference axis differs from tile axis"}
    method = method_for(ref.d_eq_um, cfg)
    base["method"] = method
    if method != cfg.large_method:
        return {**base, "status": UNSUPPORTED,
                "detail": f"{method}: PCA basis / inpainting parameters not established by evidence"}  # fmt: skip
    rows = np.asarray(rows)
    cols = np.asarray(cols)
    ring = annulus(ref.mask, ref.inner_px, ref.outer_px)
    in_ring = ring[rows, cols]
    ok = np.isfinite(ab).all(1)
    use = in_ring & ok
    if use.sum() < 3:
        return {**base, "status": INCOMPATIBLE,
                "detail": f"{int(use.sum())} complete annulus pixels (< 3)"}  # fmt: skip
    keep = axis >= cfg.axis_low_cm1
    bg = np.asarray(ab, np.float64)[use][:, keep].mean(axis=0)
    corrected = (np.asarray(ab, np.float64)[:, keep] - bg).astype(np.float32)
    return {**base, "status": COMPUTED, "background": bg.astype(np.float32),
            "corrected": corrected, "n_background_pixels": int(use.sum()),
            "detail": f"flat_annular_mean with supplied geometry inner={ref.inner_px}px "
                      f"outer={ref.outer_px}px; compat setting {cfg.setting_id} verified={cfg.verified}"}  # fmt: skip
