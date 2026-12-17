"""Acceptance tests (Phase 4 list numbers in brackets)."""

import numpy as np
import pytest

from ftir_platform.gold.baseline import asls, rubberband
from ftir_platform.gold.configuration import (
    VARIANTS,
    BaselineConfig,
    GoldConfig,
    NormalizationConfig,
    QCConfig,
    SmoothingConfig,
)
from ftir_platform.gold.grid_alignment import harmonize, is_uniform
from ftir_platform.gold.normalization import normalize
from ftir_platform.gold.preprocessing import run_batch, validate_smoothing

CFG = VARIANTS["C_asls_l2"]


def test_01_valid_real_spectrum_accepted(clean_spectrum, axis):
    r = run_batch(clean_spectrum[None], axis, CFG)
    assert r.status[0] in ("ELIGIBLE", "WARNING") and np.isfinite(r.processed[0]).all()


def test_02_invalid_spectrum_rejected_with_reason(clean_spectrum, axis):
    bad = clean_spectrum.copy()  # copy of a real spectrum with injected NaN
    bad[100] = np.nan
    r = run_batch(bad[None], axis, CFG)
    assert r.status[0] == "INVALID" and "NONFINITE" in r.reasons[0]
    assert np.isnan(r.processed[0]).all()  # nothing emitted


def test_03_input_unchanged(real_ab, axis):
    before = real_ab.copy()
    run_batch(real_ab[:64], axis, VARIANTS["D_asls_sg_l2"])
    assert np.array_equal(before, real_ab, equal_nan=True)


def test_04_native_axis_retained(real_ab, axis):
    r = run_batch(real_ab[:8], axis, CFG)
    assert r.processed.shape == (8, 882)  # same grid, no interpolation (grid="native")
    assert CFG.grid == "native"


def test_05_nonfinite_handled_safely(clean_spectrum, axis):
    x = np.stack([clean_spectrum, clean_spectrum.copy()])
    x[1, :5] = np.inf
    r = run_batch(x, axis, CFG)
    assert r.status[1] == "INVALID" and np.isfinite(r.processed[0]).all()


def test_06_constant_spectrum_safe(axis):
    r = run_batch(np.full((1, 882), 0.3, dtype=np.float32), axis, CFG)
    assert r.status[0] == "INVALID" and "FLAT_SPECTRUM" in r.reasons[0]
    out, _, ok = normalize(np.full((1, 882), 0.3), "snv")
    assert not ok[0] and np.isnan(out).all()  # no division by zero, no inf


def test_07_zero_norm_safe():
    out, _, ok = normalize(np.zeros((2, 882)), "l2")
    assert not ok.any() and not np.isinf(out).any()


def test_08_high_ab_flagging_configurable(real_ab, axis):
    from ftir_platform.gold.spectral_qc import classify, spectrum_metrics

    m = spectrum_metrics(real_ab, axis)
    _, f_lo = classify(m, QCConfig(high_ab_threshold=0.2))
    _, f_hi = classify(m, QCConfig(high_ab_threshold=50.0))
    n = lambda fl: sum(any(x.startswith("HIGH_AB") for x in f) for f in fl)  # noqa: E731
    assert n(f_lo) > n(f_hi) == 0


def test_09_asls_recovers_added_linear_baseline(clean_spectrum, axis):
    drift = np.linspace(0.0, 0.3, 882)  # known drift added to a COPY of a real spectrum
    y = clean_spectrum.astype(np.float64)
    c0 = y - asls(y)
    c1 = (y + drift) - asls(y + drift)
    assert np.max(np.abs(c1 - c0)) < 0.02  # drift removed to within 0.02 AU


def test_09b_rubberband_lower_envelope(clean_spectrum, axis):
    y = clean_spectrum.astype(np.float64)
    b = rubberband(y, axis)
    assert np.all(b <= y + 1e-9)  # convex hull lies under the spectrum


def test_11_smoothing_config_validated():
    with pytest.raises(ValueError):
        validate_smoothing(6, 2, 882)  # even
    with pytest.raises(ValueError):
        validate_smoothing(5, 4, 882)  # polyorder too high
    with pytest.raises(ValueError):
        validate_smoothing(101, 2, 882)  # window too wide relative to 882 points
    with pytest.raises(ValueError):
        GoldConfig("x", smoothing=SmoothingConfig("savgol", 8, 2)).validate()


def test_12_normalization_stable(real_ab):
    out, _, ok = normalize(real_ab[:50], "l2")
    assert np.allclose(np.linalg.norm(out[ok], axis=1), 1.0, atol=1e-9)
    out, _, ok = normalize(real_ab[:50], "snv")
    assert np.allclose(out[ok].mean(axis=1), 0, atol=1e-9) and np.allclose(out[ok].std(axis=1), 1)


def test_13_no_silent_extrapolation(axis):
    with pytest.raises(ValueError, match="extrapolation"):
        harmonize(np.zeros(882), axis, np.linspace(4100, 1100, 900))
    assert is_uniform(axis)


def test_14_config_hash_deterministic():
    a = GoldConfig("one", baseline=BaselineConfig("asls", lam=1e6, p=0.001))
    b = GoldConfig("renamed", baseline=BaselineConfig(method="asls", p=0.001, lam=1000000.0))
    c = GoldConfig("one", baseline=BaselineConfig("asls", lam=1e5, p=0.001))
    assert a.config_id == b.config_id != c.config_id
    assert len({v.config_id for v in VARIANTS.values()}) == len(VARIANTS)


def test_18_sample_261005_excluded(clean_spectrum, axis):
    r = run_batch(clean_spectrum[None], axis, CFG,
                  bronze_paths=["261005_RN0706-4_Snake_after_Boise_Owytee_Rep2/x/FPA_trans/x_0.0"])  # fmt: skip
    assert r.status[0] == "EXCLUDED" and "UNSUPPORTED_SOURCE" in r.reasons[0]


def test_19_every_input_accounted(real_ab, axis):
    x = real_ab[:200].copy()
    x[3, 7] = np.nan
    r = run_batch(x, axis, CFG)
    assert len(r.status) == 200 and set(r.status) <= {
        "ELIGIBLE",
        "WARNING",
        "EXCLUDED",
        "INVALID",
        "FAILED",
    }
    assert all(r.reasons[i] for i in range(200) if r.status[i] in ("INVALID", "EXCLUDED", "FAILED"))


def test_incompatible_config_rejected():
    with pytest.raises(ValueError):
        GoldConfig("x", normalization=NormalizationConfig("max")).validate()
    with pytest.raises(ValueError):
        GoldConfig("x", baseline=BaselineConfig("asls", p=0.9)).validate()


def test_deterministic_repeat_exact(real_ab, axis):
    a = run_batch(real_ab[:32], axis, VARIANTS["D_asls_sg_l2"]).processed
    b = run_batch(real_ab[:32], axis, VARIANTS["D_asls_sg_l2"]).processed
    assert np.array_equal(a, b, equal_nan=True)  # exact repeatability, same environment
