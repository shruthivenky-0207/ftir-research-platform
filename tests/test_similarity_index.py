"""Similarity index: resampling, scores identical to the validated matcher, deterministic Top-K."""

import numpy as np
import pytest

from ftir_platform.identification.similarity_index import (
    IndexConfig,
    SimilarityIndex,
    resample_weights,
    to_common,
)
from ftir_platform.identification.spectral_matching import _pair_scores


def test_axis_never_passes_stop():
    for start, stop, step in ((1252, 3994, 4), (1250, 3996, 4), (1200, 4000, 3.5)):
        ax = IndexConfig(start_cm1=start, stop_cm1=stop, step_cm1=step).axis()
        assert ax[0] == start and ax[-1] <= stop and ax[-1] + step > stop


@pytest.mark.parametrize("descending", [False, True])
def test_resampling_is_exact_for_linear_spectra(descending):
    src = np.linspace(1240.0, 4000.0, 870)
    if descending:
        src = src[::-1]
    dst = IndexConfig().axis()
    y = 0.002 * src + 0.3
    out = y @ resample_weights(src, dst).T
    assert np.allclose(out, 0.002 * dst + 0.3, atol=1e-9)


def test_points_outside_source_range_are_nan():
    src = np.linspace(1300.0, 3900.0, 500)
    W = resample_weights(src, np.array([1250.0, 2000.0, 3950.0]))
    assert np.isnan(W[0]).all() and np.isnan(W[2]).all() and np.isfinite(W[1]).all()


def test_mask_removes_co2_band():
    cfg = IndexConfig()
    ax = cfg.axis()[cfg.kept()]
    assert not ((ax >= 2270) & (ax <= 2430)).any()


def _lib(n=300, seed=1):
    rng = np.random.default_rng(seed)
    cfg = IndexConfig()
    p = int(cfg.kept().sum())
    base = np.sin(np.linspace(0, 12, p))
    X = (
        base[None, :] * rng.uniform(0.5, 2, (n, 1))
        + rng.normal(0, 0.3, (n, p))
        + rng.uniform(-1, 1, (n, 1))
    )
    return cfg, X


def test_scores_equal_validated_matcher():
    cfg, X = _lib()
    idx = SimilarityIndex.build(X, cfg)
    q = X[7] + 0.05
    ref = _pair_scores(X.astype(np.float32).astype(np.float64), q)
    got = idx.scores(q)
    for m in ("pearson", "cosine"):
        assert np.allclose(got[m], ref[m], atol=1e-5)
    assert np.allclose(
        got["sam"], ref["sam"], atol=2e-3
    )  # arccos amplifies float32 rounding near 0


def test_top_is_deterministic_and_respects_exclusion():
    cfg, X = _lib()
    idx = SimilarityIndex.build(X, cfg)
    top, s = idx.top(X[3], "pearson", 10)
    assert top[0] == 3 and np.all(np.diff(s[top]) <= 1e-12)
    ex = np.zeros(len(X), bool)
    ex[3] = True
    top2, _ = idx.top(X[3], "pearson", 10, exclude=ex)
    assert 3 not in top2 and list(top2) == list(idx.top(X[3], "pearson", 10, exclude=ex)[0])
    top3, s3 = idx.top(X[3], "sam", 5)
    assert np.all(np.diff(s3[top3]) >= -1e-12)  # angle: ascending


def test_derivative_ignores_constant_offset():
    cfg = IndexConfig(derivative=True)
    src = np.linspace(1240.0, 4000.0, 870)
    y = np.exp(-(((src - 2900) / 40) ** 2)) + np.exp(-(((src - 1700) / 30) ** 2))
    a = to_common(y[None, :], src, cfg)[0]
    b = to_common((y + 0.7)[None, :], src, cfg)[0]
    assert np.allclose(a, b, atol=1e-9)


def test_non_finite_rows_rejected():
    cfg, X = _lib(20)
    X[4, 10] = np.nan
    with pytest.raises(ValueError):
        SimilarityIndex.build(X, cfg)
