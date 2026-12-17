"""Anomaly scoring: correctness on a planted outlier, determinism, thresholds, contributions, immutability, real tile."""

import numpy as np
import pandas as pd
import pytest
from data.spectral_adapter import SpectralSet
from intelligence import anomaly as A
from intelligence import calculation_engine as E

TILE = "eb4f09c680ad5f1718a7ab97b88a1e46e75b10cdc2abb938e718f7d59a611c93"
AXIS = np.linspace(3996.36, 1199.86, 882)


def fixture(
    outlier=(4, 4), nan_at=None
):  # TEST FIXTURE (synthetic): smooth baseline + noise, one planted bump
    rng = np.random.default_rng(7)
    rows = cols = 10
    base = 0.5 + 0.2 * np.sin(AXIS / 400.0)
    Y, rr, cc = [], [], []
    for r in range(rows):
        for c in range(cols):
            y = base + rng.normal(0, 0.005, AXIS.size)
            if (r, c) == outlier:
                y = y + 0.4 * np.exp(-0.5 * ((AXIS - 2900) / 30) ** 2)
            if (r, c) == nan_at:
                y[10] = np.nan
            Y.append(y)
            rr.append(r)
            cc.append(c)
    meta = pd.DataFrame({"pixel_row": rr, "pixel_col": cc, "tile": "fixture"})
    return SpectralSet("fixture", AXIS, np.array(Y), meta, "SYNTHETIC_FIXTURE", "absorbance")


@pytest.mark.parametrize("method", list(A.METHODS))
def test_planted_outlier_ranks_first_and_is_flagged(method):
    s = fixture()
    R = A.score(s, method)
    top = R.ranking()[0]
    assert (int(s.meta.pixel_row[top]), int(s.meta.pixel_col[top])) == (4, 4) and R.flagged[top]


def test_robust_score_formula_reproducible():
    s = fixture()
    R = A.score(s, "robust")
    Y = np.asarray(s.spectra, float)
    med = np.median(Y, axis=0)
    scale = np.maximum(
        1.4826 * np.median(np.abs(Y - med), axis=0), A.EPS_FRAC * np.median(np.abs(Y))
    )
    i = 44
    assert R.scores[i] == pytest.approx(np.sqrt(np.mean(((Y[i] - med) / scale) ** 2)))
    assert R.contributions[i].sum() == pytest.approx(AXIS.size * R.scores[i] ** 2)


def test_contributions_point_to_the_planted_band():
    s = fixture()
    R = A.score(s, "robust")
    bands = A.band_contributions(R, 44, AXIS)
    assert bands[0]["band_cm1"] == "2800–3100" and sum(
        b["share_pct"] for b in bands
    ) == pytest.approx(100.0)


def test_rankings_are_deterministic_and_tie_break_by_index():
    s = fixture()
    a, b = A.score(s, "pca", k=3), A.score(s, "pca", k=3)
    assert np.array_equal(a.ranking(), b.ranking())
    tied = A.AnomalyResult(
        "robust",
        {},
        np.array([1.0, 2.0, 2.0, np.nan]),
        np.zeros(4),
        np.zeros(4, bool),
        np.zeros((4, 1)),
        np.zeros((4, 1)),
    )
    assert tied.ranking().tolist() == [1, 2, 0]


def test_threshold_controls_flags_monotonically():
    s = fixture()
    counts = [int(A.score(s, "robust", threshold=t).flagged.sum()) for t in (2.0, 3.5, 6.0)]
    assert counts[0] >= counts[1] >= counts[2]


def test_missing_spectra_not_scored_and_inputs_unchanged():
    s = fixture(nan_at=(0, 0))
    before = np.array(s.spectra, copy=True)
    R = A.score(s, "spatial")
    assert 0 in R.not_scored and np.isnan(R.scores[0])
    assert np.array_equal(np.asarray(s.spectra), before, equal_nan=True)


def test_rejects_non_absorbance_and_tiny_population():
    s = fixture()
    s2 = SpectralSet(
        "x", AXIS, np.asarray(s.spectra), s.meta, "SYNTHETIC_FIXTURE", "single_channel"
    )
    with pytest.raises(ValueError):
        A.score(s2, "robust")
    with pytest.raises(ValueError):
        A.score(s.subset(np.arange(s.n) < 5), "robust")


def test_real_tile_scores_cached_and_method_agreement_defined():
    R1 = E.tile_anomaly(TILE, "robust")
    R2 = E.tile_anomaly(TILE, "robust")
    assert R1 is R2 and np.isfinite(R1.scores).sum() == 1024
    cmp = A.compare_methods({m: E.tile_anomaly(TILE, m) for m in A.METHODS})
    assert set(cmp["spearman"]) == {"robust vs pca", "robust vs spatial", "pca vs spatial"}
    assert all(-1 <= v <= 1 for v in cmp["spearman"].values())
