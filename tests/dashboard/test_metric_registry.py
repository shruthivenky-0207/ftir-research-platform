"""Metric registry: correct values, denominators, scopes, nulls, precision, units, explanations."""

import numpy as np
import pytest
from intelligence.metric_registry import DEFINITIONS, Scope, compute, explain

TILE = Scope("TILE", "test tile", "TEST FIXTURE")
AXIS = np.linspace(3996.36, 1199.86, 882)


def test_every_definition_is_complete():
    for d in DEFINITIONS.values():
        assert d.formula and d.explanation and d.why and d.units and d.status and d.null_rule


def test_warning_rate_substitution_exact():
    r = compute(
        "qc_warning_rate",
        TILE,
        counts={"ELIGIBLE": 940, "WARNING": 84, "EXCLUDED": 0, "INVALID": 0},
    )
    assert r.numerator == 84 and r.denominator == 1024
    assert r.value == pytest.approx(8.203125) and r.substitution == "(84 / 1,024) × 100 = 8.203125%"


def test_failed_rate_uses_invalid_plus_excluded_over_all_inspected():
    r = compute(
        "qc_failed_rate", TILE, counts={"ELIGIBLE": 10, "WARNING": 5, "EXCLUDED": 3, "INVALID": 2}
    )
    assert (r.numerator, r.denominator) == (5, 20) and r.value == 25.0


def test_zero_denominator_is_not_defined():
    r = compute(
        "qc_warning_rate", TILE, counts={"ELIGIBLE": 0, "WARNING": 0, "EXCLUDED": 0, "INVALID": 0}
    )
    assert r.value is None and r.formatted() == "not defined"


def test_missing_spectra_vs_missing_points_are_distinct():
    Y = np.ones((4, 882))  # TEST FIXTURE
    Y[0, :10] = np.nan
    a = compute("missing_spectra_rate", TILE, spectra=Y)
    b = compute("missing_point_rate", TILE, spectra=Y)
    assert (a.numerator, a.denominator) == (1, 4) and (b.numerator, b.denominator) == (10, 4 * 882)


def test_high_absorbance_ignores_nan_and_all_nan_rows():
    Y = np.zeros((3, 882))  # TEST FIXTURE
    Y[0, 5] = 3.0
    Y[1, :] = np.nan
    r = compute("high_absorbance_rate", TILE, spectra=Y)
    assert (r.numerator, r.denominator) == (1, 2) and r.value == 50.0


def test_mean_absorbance_window_and_null_rule():
    Y = np.vstack([np.full(882, 1.0), np.full(882, 3.0)])  # TEST FIXTURE
    Y[0, 0] = np.nan
    r = compute("mean_absorbance", TILE, spectra=Y, axis=AXIS, window=(1100, 4100))
    assert r.denominator == 2 * 882 - 1 and r.value == pytest.approx((881 * 1 + 882 * 3) / 1763)
    assert r.units == "absorbance units"


def test_input_arrays_never_modified():
    Y = np.random.default_rng(0).random((5, 882))
    before = Y.copy()
    for m in (
        "high_absorbance_rate",
        "max_absorbance",
        "snr_median",
        "baseline_drift_median",
        "qc_warning_rate",
    ):
        compute(m, TILE, spectra=Y, axis=AXIS)
    assert np.array_equal(Y, before)


def test_similarity_is_never_confidence():
    a = np.arange(1.0, 883.0)
    r = compute(
        "spectral_similarity", Scope("SPECTRUM", "a vs a", "TEST FIXTURE"), spectra=a, other=a
    )
    assert r.value == pytest.approx(1.0) and "not polymer confidence" in r.note.lower().replace(
        "is not", "not"
    )


def test_completeness_undefined_without_inventory():
    r = compute("sample_completeness", Scope("SAMPLE", "s", "t"), expected=0, decoded=0)
    assert r.value is None
    r2 = compute("sample_completeness", Scope("SAMPLE", "s", "t"), expected=2515, decoded=2514)
    assert r2.value == pytest.approx(99.96023856858847)


def test_explanation_has_all_seven_parts_and_real_numbers():
    r = compute(
        "qc_warning_rate",
        Scope("LOCAL_SLICE", "slice", "x"),
        counts={"ELIGIBLE": 3, "WARNING": 1, "EXCLUDED": 0, "INVALID": 0},
    )
    ex = explain(r)
    for part in (
        "What it measures",
        "Why it matters",
        "Formula",
        "With these numbers",
        "Scope and source",
        "Assumptions",
        "Limitations",
    ):
        assert part in ex
    assert (
        "(1 / 4) × 100 = 25%" in ex["With these numbers"]
        and "not a random sample" in ex["Limitations"]
    )


def test_unknown_scope_kind_rejected():
    with pytest.raises(ValueError):
        Scope("EVERYTHING", "x", "y")
