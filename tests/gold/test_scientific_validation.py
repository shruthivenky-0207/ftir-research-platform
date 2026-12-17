"""Engineering-level scientific checks on REAL spectra. Passing these is NOT scientific acceptance."""

import numpy as np

from ftir_platform.gold.baseline import asls, rubberband
from ftir_platform.gold.configuration import VARIANTS
from ftir_platform.gold.preprocessing import peak_preservation, run_batch
from ftir_platform.gold.spectral_qc import spectrum_metrics

SP = (3996.3595174737193 - 1199.860125182737) / 881


def _eligible(real_ab, axis, n=300):
    r = run_batch(real_ab[: n * 3], axis, VARIANTS["A_control"])
    return real_ab[: n * 3][np.isin(r.status, ["ELIGIBLE", "WARNING"])][:n]


def test_10_baseline_preserves_clear_peaks(real_ab, axis):
    ys = _eligible(real_ab, axis)
    noise = spectrum_metrics(ys, axis)["noise_quiet"]
    tot = lost = 0
    for y, nz in zip(ys.astype(np.float64), noise, strict=True):
        p = peak_preservation(y, y - asls(y), nz, SP)
        tot += p["n_clear_raw"]
        lost += p["lost_clear"]
    assert tot > 0 and lost / tot <= 0.02  # engineering tolerance, see phase4_scientific_validation


def test_no_artificial_large_peaks_from_baseline(real_ab, axis):
    ys = _eligible(real_ab, axis, 100).astype(np.float64)
    for y in ys:
        z = y - rubberband(y, axis)
        assert (
            z.max() <= np.ptp(y) + 1e-9
        )  # correction cannot create signal above the original range


def test_smoothing_degrades_peaks_vs_unsmoothed(real_ab, axis):
    """Documents the benchmark finding: SG(7,2) loses more clear peaks than no smoothing."""
    ys = _eligible(real_ab, axis, 150)
    noise = spectrum_metrics(ys, axis)["noise_quiet"]
    rc = run_batch(ys, axis, VARIANTS["C_asls_l2"]).processed
    rd = run_batch(ys, axis, VARIANTS["D_asls_sg_l2"]).processed
    lc = sum(
        peak_preservation(y, c, n, SP)["lost_clear"]
        for y, c, n in zip(ys.astype(float), rc.astype(float), noise, strict=True)
    )
    ld = sum(
        peak_preservation(y, d, n, SP)["lost_clear"]
        for y, d, n in zip(ys.astype(float), rd.astype(float), noise, strict=True)
    )
    assert ld >= lc


def test_zero_variance_and_near_empty_inputs(axis):
    x = np.zeros((3, 882), dtype=np.float32)
    x[1] = 1e-9
    x[2, 0] = 1e-3  # near-empty: single tiny point
    r = run_batch(x, axis, VARIANTS["C_asls_snv"])
    assert not np.isinf(r.processed).any()
    assert all(s in ("INVALID", "FAILED", "WARNING", "ELIGIBLE") for s in r.status)
    assert all(r.reasons[i] for i in range(3) if r.status[i] in ("INVALID", "FAILED"))
