"""Enhanced, explainable quality metrics for one FPA tile (EXPERIMENTAL rules; none lab-approved).

Design rules
  * Every metric is a continuous measurement on the data as recorded (absorbance AU, single channel
    arb. units, wavenumber cm^-1). Reason codes are derived from metrics + versioned thresholds
    (config.EnhancedQualityConfig). Neither changes a value nor removes a spectrum.
  * Artifact vs. real feature is decided with SPATIAL context: an acquisition artifact is local to one
    pixel (or one detector row/column); a real particle produces the same spectral deviation in
    neighbouring pixels. A deviating pixel whose deviation vector points the same way as >= N of its
    neighbours' gets COHERENT_REGION (likely real feature), never an artifact code.
  * A reason code is never a polymer label and never an exclusion decision (see decisions()).

Spectrum-level reason codes
  NONFINITE          any NaN/inf in AB, ScSm or ScRf
  FLAT               AB peak-to-peak < flat_ptp (constant spectrum)
  DEAD_ELEMENT       ScSm peak-to-peak < dead_sm_rel x tile-median ScSm peak-to-peak
  SATURATED          share of points with AB > saturation_ab >= saturation_frac (measurement-limited,
                     usually a thick/opaque particle: physical, NOT an acquisition artifact)
  SPIKE              neighbour-referenced 2nd-difference robust z (local noise) >= spike_z, width <=
                     spike_max_width, searched only at >= spike_min_cm1 (the low-transmission edge below is
                     pending lab review)
  DRIFT_OUTLIER      |robust z| (within tile) of the high-end minus low-end baseline offset >= drift_z,
                     and not part of a coherent region
  ISOLATED_OUTLIER   robust z of the neighbour-referenced distance >= isolation_z, and fewer than
                     coherence_min_neighbours neighbours share the deviation. INFORMATIONAL: a 1-pixel
                     deviation with band structure may be a sub-pixel real particle.
  ISOLATED_BROADBAND ISOLATED_OUTLIER whose deviation is >= broadband_frac offset + slope (energy share of
                     the projection on {1, wavenumber}) AND whose remaining structure is <= band_structure_max
                     x the median of background-like pixels (population z < 2): offset-like, no bands -> artifact
  COHERENT_REGION    population robust z >= isolation_z AND >= coherence_min_neighbours neighbours share
                     the deviation (cosine >= coherence_cos): likely real particle / feature (informational)
  STRIPE_ROW/STRIPE_COL  pixel lies on a detector row/column whose quiet-region level steps away from both
                     adjacent rows/columns (robust z >= stripe_z, >= stripe_min_frac of it same sign)
"""

from __future__ import annotations

import numpy as np

from ..gold.spectral_qc import region_mask
from .baseline import MAD_K, nanmedian_lastaxis, robust_scale, robust_z_of, spatial_reference
from .config import EnhancedQualityConfig

ARTIFACT_CODES = ("NONFINITE", "FLAT", "DEAD_ELEMENT", "SPIKE", "DRIFT_OUTLIER", "ISOLATED_BROADBAND",
                  "STRIPE_ROW", "STRIPE_COL")  # fmt: skip
INFO_CODES = ("SATURATED", "COHERENT_REGION", "ISOLATED_OUTLIER")
ALL_CODES = ARTIFACT_CODES + INFO_CODES
SPIKE_BLOCK = 32  # points per local-noise block (~100 cm^-1 on this axis)
SPIKE_WIDTH_WINDOW = 8  # points searched either side of a spike candidate for its width


class _warn_off:
    def __enter__(self):
        import warnings

        self._w = warnings.catch_warnings()
        self._w.__enter__()
        warnings.simplefilter("ignore", RuntimeWarning)

    def __exit__(self, *a):
        return self._w.__exit__(*a)


def _rz(x: np.ndarray, floor: float = 1e-12) -> np.ndarray:
    ok = np.isfinite(x)
    out = np.full(x.shape, np.nan)
    if ok.sum() < 3:
        return out
    m = np.median(x[ok])
    s = max(MAD_K * float(np.median(np.abs(x[ok] - m))), floor)
    out[ok] = (x[ok] - m) / s
    return out


def _spike(R: np.ndarray, valid: np.ndarray, cfg: EnhancedQualityConfig):
    """Per-spectrum max spike z, its point index and width, on the neighbour residual R (n, p).

    Noise is LOCAL to the pixel and the axis position: robust MAD of the 2nd difference in blocks of
    SPIKE_BLOCK points of the same spectrum. Absorbance noise grows ~10^AB, so a tile-wide or
    per-spectrum scale would call every absorbing particle 'spiky'. Points that are not `valid`
    (saturated / non-finite, and their neighbours) are never spike candidates.
    """
    n, p = R.shape
    d2 = np.full_like(R, np.nan)
    d2[:, 1:-1] = R[:, 2:] - 2.0 * R[:, 1:-1] + R[:, :-2]
    d2 = np.where(valid, d2, np.nan)
    nb_ = -(-p // SPIKE_BLOCK)
    pad = np.full((n, nb_ * SPIKE_BLOCK), np.nan)
    pad[:, :p] = d2
    blk = pad.reshape(n, nb_, SPIKE_BLOCK)
    with np.errstate(all="ignore"), _warn_off():
        med = nanmedian_lastaxis(blk)
        noise = MAD_K * nanmedian_lastaxis(np.abs(blk - med))
    z = (np.abs(blk - med) / np.maximum(np.nan_to_num(noise, nan=np.inf), 1e-12)).reshape(n, -1)
    z = np.nan_to_num(z[:, :p], nan=0.0)
    j = np.argmax(z, axis=1)
    zmax = z[np.arange(n), j]
    # width (candidates only; 0 = not evaluated): contiguous points around j whose excursion from the
    # LOCAL baseline (median of R at j-8..j-3 and j+3..j+8) is >= half the peak excursion, searched
    # within +-SPIKE_WIDTH_WINDOW points (anything wider is a band, not a spike)
    width = np.zeros(n, dtype=np.int32)
    W = SPIKE_WIDTH_WINDOW
    for i in np.where(zmax >= cfg.spike_z)[0]:  # only candidate rows (rare)
        jj = int(j[i])
        side = np.r_[R[i, max(0, jj - W) : max(0, jj - 2)], R[i, jj + 3 : jj + W + 1]]
        base = float(np.median(side)) if side.size else 0.0
        half = 0.5 * abs(R[i, jj] - base)
        a = b = jj
        while a > max(0, jj - W) and abs(R[i, a - 1] - base) >= half:
            a -= 1
        while b < min(p - 1, jj + W) and abs(R[i, b + 1] - base) >= half:
            b += 1
        width[i] = b - a + 1
    return zmax, j, width


def _components(mask_grid: np.ndarray) -> tuple[int, int]:
    """Number of 8-connected components and the largest one's size (pure numpy flood fill)."""
    R, C = mask_grid.shape
    seen = np.zeros_like(mask_grid, dtype=bool)
    n, largest = 0, 0
    for r0, c0 in zip(*np.where(mask_grid), strict=True):
        if seen[r0, c0]:
            continue
        n += 1
        stack, size = [(r0, c0)], 0
        seen[r0, c0] = True
        while stack:
            r, c = stack.pop()
            size += 1
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    rr, cc = r + dr, c + dc
                    if 0 <= rr < R and 0 <= cc < C and mask_grid[rr, cc] and not seen[rr, cc]:
                        seen[rr, cc] = True
                        stack.append((rr, cc))
        largest = max(largest, size)
    return n, largest


def _line_steps(q_grid: np.ndarray, axis: int, floor: float, cfg) -> tuple[np.ndarray, np.ndarray]:
    """Robust z of each row (axis=1) / column (axis=0) median level minus the mean of its neighbours."""
    with np.errstate(all="ignore"):
        lev = np.nanmedian(q_grid, axis=axis)
    k = lev.size
    nb = np.empty(k)
    nb[1:-1] = 0.5 * (lev[:-2] + lev[2:])
    nb[0], nb[-1] = lev[1], lev[-2]
    step = lev - nb
    z = _rz(step, floor)
    # same-sign share: pixels of the line on the same side of the neighbour level as the step
    lines = q_grid if axis == 1 else q_grid.T  # (k, m)
    with np.errstate(invalid="ignore"):
        same = np.nanmean(np.sign(lines - nb[:, None]) == np.sign(step)[:, None], axis=1)
    a = np.abs(np.nan_to_num(step))
    # a stripe is a LOCAL maximum of |step|: its neighbours show an echo of half the size, opposite sign
    local_max = a >= np.maximum(np.r_[0.0, a[:-1]], np.r_[a[1:], 0.0])
    hit = (np.abs(np.nan_to_num(z)) >= cfg.stripe_z) & (same >= cfg.stripe_min_frac) & local_max
    return z, hit


def tile_quality(ab, sm, rf, axis, rows, cols, cfg: EnhancedQualityConfig, *, gold_metrics=None,
                 spatial_ref=None, robust=None) -> dict:  # fmt: skip
    """All enhanced metrics for one tile. Returns {'pixel': {name: (n,) array}, 'codes': list[list],
    'tile': {name: scalar/list}, 'neighbour_ref': (n, p) or None}.

    spatial_ref: optional precomputed neighbour-median reference (n, p) and counts, shared with the
    baseline spatial detector so the neighbour stack is built once per tile.
    """
    ab = np.asarray(ab, dtype=np.float64)
    sm = np.asarray(sm, dtype=np.float64)
    rf = np.asarray(rf, dtype=np.float64)
    rows = np.asarray(rows, dtype=np.int64)
    cols = np.asarray(cols, dtype=np.int64)
    n, p = ab.shape
    ok = np.isfinite(ab).all(1) & np.isfinite(sm).all(1) & np.isfinite(rf).all(1)
    nonfinite = (~np.isfinite(ab)).sum(1) + (~np.isfinite(sm)).sum(1) + (~np.isfinite(rf)).sum(1)

    with np.errstate(all="ignore"), _warn_off():
        ptp = np.nanmax(ab, 1) - np.nanmin(ab, 1)
        sm_ptp = np.nanmax(sm, 1) - np.nanmin(sm, 1)
        sm_ptp_rel = sm_ptp / np.nanmedian(sm_ptp[ok]) if ok.any() else np.full(n, np.nan)
        sat_frac = np.nanmean(ab > cfg.saturation_ab, axis=1)
        hi = np.nanmean(ab[:, region_mask(axis, "HIGH_END")], 1)
        lo = np.nanmean(ab[:, region_mask(axis, "LOW_END")], 1)
        drift = hi - lo
        q = np.nanmedian(ab[:, region_mask(axis, "QUIET")], 1)
    noise = (gold_metrics or {}).get("noise_quiet")
    noise_med = float(np.nanmedian(noise)) if noise is not None else 1e-4

    # population deviation (same robust scaling as the baseline detector)
    Z = np.where(ok[:, None], ab, np.nan)
    ok_ab = np.isfinite(ab).all(1)
    if robust is not None:
        med, scale = robust
    elif ok_ab.sum() >= 10:
        med, scale = robust_scale(ab)
    else:
        with _warn_off():
            med, scale = np.nanmedian(Z, 0), np.ones(p)
    D = (Z - med) / scale
    with _warn_off():
        pop = np.sqrt(np.nanmean(D**2, axis=1))
    pop_z = robust_z_of(np.where(ok, pop, np.nan))

    # neighbour reference (computed once; may be shared with the baseline spatial method)
    # neighbour reference on AB-complete spectra (computed once; shared with the baseline spatial method)
    nb, cnt, ref = spatial_ref if spatial_ref is not None else spatial_reference(ab, rows, cols, 3)
    have_ref = np.isfinite(ref).all(1)
    ref_used = np.where(have_ref[:, None], ref, med)  # edge fallback: tile median
    Rres = np.where(ok[:, None], ab - ref_used, np.nan)
    with _warn_off():
        nbd = np.sqrt(np.nanmean((Rres / scale) ** 2, axis=1))
    iso_z = robust_z_of(np.where(ok, nbd, np.nan))

    # coherence: cosine between a pixel's deviation and each neighbour's deviation
    Dn = np.nan_to_num(D)
    norms = np.linalg.norm(Dn, axis=1) + 1e-300
    Dstack = (nb - med) / scale  # (8, n, p) neighbour deviations (NaN where missing)
    cos = np.nansum(Dstack * Dn[None], axis=2) / (
        np.sqrt(np.nansum(Dstack**2, axis=2)) * norms[None] + 1e-300
    )
    cos = np.where(np.isfinite(nb[:, :, 0]), cos, np.nan)
    n_coherent = np.nansum(cos >= cfg.coherence_cos, axis=0).astype(np.int32)
    coherent = (np.nan_to_num(pop_z, nan=-np.inf) >= cfg.isolation_z) & (
        n_coherent >= cfg.coherence_min_neighbours
    )

    sat_pts = ab > cfg.saturation_ab
    valid = ok[:, None] & ~(sat_pts | np.roll(sat_pts, 1, 1) | np.roll(sat_pts, -1, 1))
    valid &= (axis >= cfg.spike_min_cm1)[None, :]
    spike_z, spike_j, spike_w = _spike(np.nan_to_num(Rres), valid, cfg)
    spike_z = np.where(ok, spike_z, np.nan)
    # broadband share of the neighbour residual (offset + slope), on the spike search range
    sel = axis >= cfg.spike_min_cm1
    B = np.vstack([np.ones(sel.sum()), (axis[sel] - axis[sel].mean()) / np.ptp(axis[sel])]).T
    Q, _ = np.linalg.qr(B)
    rr = np.nan_to_num(Rres[:, sel])
    proj = rr @ Q
    broadband = np.sum(proj**2, axis=1) / (np.sum(rr**2, axis=1) + 1e-300)
    # structure left after removing offset + slope, relative to BACKGROUND-LIKE pixels of the tile
    # (population z < 2, so particle-dense tiles do not inflate the reference): ~1 when only the usual
    # pixel-to-neighbour differences remain (offset/gain artifact), >> 1 for a particle with bands
    struct_rms = np.sqrt(np.mean((rr - proj @ Q.T) ** 2, axis=1))
    bg = ok & (np.nan_to_num(pop_z, nan=np.inf) < 2.0)
    bg = bg if bg.sum() >= 10 else ok
    typical = float(np.median(struct_rms[bg])) if bg.any() else np.nan
    band_structure = (
        np.where(ok, struct_rms / max(typical, 1e-12), np.nan)
        if np.isfinite(typical)
        else np.full(n, np.nan)
    )
    drift_z = _rz(np.where(ok, drift, np.nan), floor=max(noise_med, 1e-6))

    # stripes on the quiet-region level grid
    R_, C_ = int(rows.max()) + 1, int(cols.max()) + 1
    qg = np.full((R_, C_), np.nan)
    qg[rows, cols] = np.where(ok, q, np.nan)
    row_z, row_hit = _line_steps(qg, 1, max(noise_med, 1e-6), cfg)
    col_z, col_hit = _line_steps(qg, 0, max(noise_med, 1e-6), cfg)

    codes: list[list[str]] = [[] for _ in range(n)]

    def add(mask, code):
        for i in np.where(mask)[0]:
            codes[i].append(code)

    add(nonfinite > 0, "NONFINITE")
    add(ok & (np.nan_to_num(ptp, nan=0) < cfg.flat_ptp), "FLAT")
    add(ok & (np.nan_to_num(sm_ptp_rel, nan=1) < cfg.dead_sm_rel), "DEAD_ELEMENT")
    add(np.nan_to_num(sat_frac) >= cfg.saturation_frac, "SATURATED")
    add((np.nan_to_num(spike_z) >= cfg.spike_z) & (spike_w <= cfg.spike_max_width), "SPIKE")
    add(~coherent & (np.abs(np.nan_to_num(drift_z)) >= cfg.drift_z), "DRIFT_OUTLIER")
    isolated = ok & ~coherent & (np.nan_to_num(iso_z, nan=-np.inf) >= cfg.isolation_z)
    gain_like = (broadband >= cfg.broadband_frac) & (
        np.nan_to_num(band_structure, nan=np.inf) <= cfg.band_structure_max
    )
    add(isolated & gain_like, "ISOLATED_BROADBAND")
    add(isolated, "ISOLATED_OUTLIER")
    add(coherent, "COHERENT_REGION")
    add(row_hit[rows], "STRIPE_ROW")
    add(col_hit[cols], "STRIPE_COL")

    artifact = np.array([any(c in ARTIFACT_CODES for c in cs) for cs in codes])
    # one continuous artifact score: max over normalized artifact components (1.0 = rule threshold)
    comp = np.vstack([
        np.where(spike_w <= cfg.spike_max_width, np.nan_to_num(spike_z) / cfg.spike_z, 0.0),
        np.where(coherent | ~gain_like, 0.0,
                 np.nan_to_num(iso_z, nan=0) / cfg.isolation_z),
        np.where(coherent, 0.0, np.abs(np.nan_to_num(drift_z)) / cfg.drift_z),
        np.abs(np.nan_to_num(row_z))[rows] / cfg.stripe_z * row_hit[rows],
        np.abs(np.nan_to_num(col_z))[cols] / cfg.stripe_z * col_hit[cols],
        np.where((nonfinite > 0) | (ok & (np.nan_to_num(ptp, nan=0) < cfg.flat_ptp))
                 | (ok & (np.nan_to_num(sm_ptp_rel, nan=1) < cfg.dead_sm_rel)), np.inf, 0.0),
    ])  # fmt: skip
    artifact_score = comp.max(0)

    grid = np.zeros((R_, C_), dtype=bool)
    grid[rows, cols] = artifact
    edge = (rows == 0) | (cols == 0) | (rows == R_ - 1) | (cols == C_ - 1)
    nb_art = np.zeros(n, dtype=np.int32)
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if dr or dc:
                rr, cc = rows + dr, cols + dc
                inside = (rr >= 0) & (rr < R_) & (cc >= 0) & (cc < C_)
                nb_art[inside] += grid[rr[inside], cc[inside]]
    n_comp, largest = _components(grid)
    edge_rate = float(artifact[edge].mean()) if edge.any() else float("nan")
    int_rate = float(artifact[~edge].mean()) if (~edge).any() else float("nan")

    pixel = {
        "n_nonfinite": nonfinite.astype(np.int32), "ab_ptp": ptp, "sm_ptp_rel": sm_ptp_rel,
        "saturation_frac": sat_frac, "baseline_offset_ab": drift, "baseline_offset_z": drift_z,
        "quiet_level_ab": q, "population_distance": pop, "population_z": pop_z,
        "neighbour_distance": nbd, "neighbour_z": iso_z, "broadband_share": broadband, "band_structure": band_structure, "n_neighbours": cnt.astype(np.int32),
        "n_coherent_neighbours": n_coherent, "spike_z": spike_z,
        "spike_cm1": np.where(np.isfinite(spike_z), axis[spike_j], np.nan), "spike_width": spike_w,
        "artifact_score": artifact_score, "artifact_candidate": artifact,
        "n_artifact_neighbours": nb_art,
    }  # fmt: skip
    counts = {c: int(sum(c in cs for cs in codes)) for c in ALL_CODES}
    tile = {
        "n_spectra": n,
        "n_complete": int(ok.sum()),
        "reason_counts": counts,
        "artifact_candidates": int(artifact.sum()),
        "artifact_frac": float(artifact.mean()),
        "isolated_artifacts": int((artifact & (nb_art == 0)).sum()),
        "edge_artifact_rate": edge_rate,
        "interior_artifact_rate": int_rate,
        "edge_enrichment": (edge_rate / int_rate) if int_rate > 0 else float("nan"),
        "artifact_components": n_comp,
        "largest_artifact_component": largest,
        "coherent_region_pixels": int(coherent.sum()),
        "stripe_rows": [int(r) for r in np.where(row_hit)[0]],
        "stripe_cols": [int(c) for c in np.where(col_hit)[0]],
        "row_step_z_max": float(np.nanmax(np.abs(row_z))) if np.isfinite(row_z).any() else None,
        "col_step_z_max": float(np.nanmax(np.abs(col_z))) if np.isfinite(col_z).any() else None,
        "median_noise_quiet_ab": noise_med,
        "median_quiet_level_ab": float(np.nanmedian(q)) if np.isfinite(q).any() else None,
    }
    return {"pixel": pixel, "codes": codes, "tile": tile}


# --------------------------------------------------------------------------- sample level
SAMPLE_METRICS = {  # metric -> (description, denominator, floor)
    "artifact_frac": ("share of pixels with any artifact code", "n_spectra", 2 / 1024),
    "isolated_frac": ("share of pixels that are isolated artifacts", "n_spectra", 2 / 1024),
    "saturated_frac": ("share of SATURATED pixels", "n_spectra", 2 / 1024),
    "nonfinite_frac": ("share of pixels with NaN/inf", "n_spectra", 2 / 1024),
    "median_noise_quiet_ab": ("median quiet-region noise (AU)", "complete spectra", 1e-5),
    "median_quiet_level_ab": ("median quiet-region absorbance (AU)", "complete spectra", 1e-3),
}


def sample_outliers(tiles: list[dict], cfg: EnhancedQualityConfig) -> list[dict]:
    """Leave-one-out robust z of each tile metric against the other tiles of the same comparable group.

    tiles: dicts with keys sample_id, tile_id, group_key (instrument settings) and SAMPLE_METRICS.
    Returns one row per (tile, metric) with value, reference median / MAD / n, z, status and reason.
    """
    out = []
    by_group: dict[tuple, list[dict]] = {}
    for t in tiles:
        by_group.setdefault((t["sample_id"], t["group_key"]), []).append(t)
    for (sample, group), ts in sorted(by_group.items()):
        for t in ts:
            ref = [u for u in ts if u["tile_id"] != t["tile_id"]]
            for m, (desc, den, floor) in SAMPLE_METRICS.items():
                v = t.get(m)
                vals = np.array([u[m] for u in ref if u.get(m) is not None and np.isfinite(u[m])])
                row = {"sample_id": sample, "group_key": group, "tile_id": t["tile_id"], "metric": m,
                       "description": desc, "denominator": den, "value": v, "n_reference": int(vals.size),
                       "reference_group": f"other tiles of {sample} with {group}"}  # fmt: skip
                if v is None or not np.isfinite(v):
                    row.update(status="NOT_MEASURED", z=None, reference_median=None,
                               reference_mad=None, reason="metric undefined for this tile")  # fmt: skip
                elif vals.size < cfg.min_reference_tiles:
                    row.update(status="INSUFFICIENT_REFERENCE", z=None, reference_median=None,
                               reference_mad=None,
                               reason=f"{vals.size} comparable tiles < {cfg.min_reference_tiles}")  # fmt: skip
                else:
                    med = float(np.median(vals))
                    mad = float(MAD_K * np.median(np.abs(vals - med)))
                    z = (v - med) / max(mad, floor)
                    flag = abs(z) >= cfg.sample_outlier_z
                    row.update(status="OUTLIER" if flag else "TYPICAL", z=float(z),
                               reference_median=med, reference_mad=mad,
                               reason=(f"{desc} = {v:.4g} vs median {med:.4g} of {vals.size} tiles "
                                       f"(robust z {z:+.1f}, |z| >= {cfg.sample_outlier_z})") if flag else "")  # fmt: skip
                out.append(row)
    return out
