import numpy as np

from ftir_platform.gold.configuration import QCConfig
from ftir_platform.gold.spectral_qc import RULES, classify, spectrum_metrics, validate_axis


def test_axis_validation(axis):
    assert validate_axis(axis, 882) == []
    assert "INVALID_AXIS" in validate_axis(
        np.r_[axis[:10], axis[9], axis[11:]], 882
    )  # duplicate wn
    assert "INVALID_LENGTH" in validate_axis(axis[:-1], 882)
    assert "INSUFFICIENT_COVERAGE" in validate_axis(np.linspace(2000, 1500, 882), 882)


def test_statuses_mutually_exclusive_and_complete(real_ab, axis):
    st, flags = classify(spectrum_metrics(real_ab, axis), QCConfig())
    assert set(st) <= {"ELIGIBLE", "WARNING", "EXCLUDED", "INVALID"}
    assert len(st) == len(real_ab)
    for s, f in zip(st, flags, strict=True):
        assert (s == "ELIGIBLE") == (not f) or s in ("INVALID", "EXCLUDED")


def test_every_flag_has_documented_rule(real_ab, axis):
    _, flags = classify(spectrum_metrics(real_ab, axis), QCConfig(water_flag=True))
    assert {f for fl in flags for f in fl} <= set(RULES)


def test_water_flag_disabled_by_default(real_ab, axis):
    _, flags = classify(spectrum_metrics(real_ab, axis), QCConfig())
    assert not any("WATER_VAPOUR" in f for f in flags)


def test_metrics_do_not_modify_input(real_ab, axis):
    before = real_ab.copy()
    spectrum_metrics(real_ab, axis)
    assert np.array_equal(before, real_ab, equal_nan=True)


def test_extreme_absorbance_classified(clean_spectrum, axis):
    x = np.tile(clean_spectrum, (2, 1)).astype(np.float64)
    x[0] += 3.0  # copy of a real spectrum pushed above threshold across the whole axis
    x[1, 400:410] = 4.0  # copy with a narrow saturated band
    st, flags = classify(spectrum_metrics(x, axis), QCConfig())
    assert st[0] == "EXCLUDED" and "HIGH_AB_BROADBAND" in flags[0]
    assert st[1] == "WARNING" and "HIGH_AB_BANDS" in flags[1]
