"""[11][12] QC flag display and exploratory thresholds (in-memory, nothing written)."""

import numpy as np
import pytest
from components.metrics import EXPLORATORY_WARNING
from data import local_loader as L
from views.quality_control import explore_thresholds

need = pytest.mark.skipif(not L.PILOT.exists(), reason="local pilot extract not present")


@need
def test_11_silver_qc_flags_available_for_display():
    idx = L.pilot_index()
    flagged = idx.qc_flags.map(len) > 0
    assert flagged.any() and (~flagged).any()
    assert {f for fl in idx.qc_flags for f in fl} <= {
        "AB_ABOVE_2_5",
        "AB_BELOW_NEG_0_1",
        "NONFINITE_VALUES",
    }


@need
def test_12_threshold_exploration_changes_counts_without_writing():
    s = L.load_pilot_tile(L.pilot_index().query("stratum == 'high_ab'").source_sha256.iloc[0])
    before = np.array(s.spectra)
    st_lo, _, m = explore_thresholds(s.spectra, s.axis, 1.5, -0.1, 0.5)
    st_hi, _, _ = explore_thresholds(s.spectra, s.axis, 3.5, -0.1, 0.5)
    assert (st_lo == "WARNING").sum() >= (st_hi == "WARNING").sum()
    assert len(st_lo) == s.n  # nothing removed
    assert np.array_equal(before, s.spectra, equal_nan=True)
    assert "laboratory-approved" in EXPLORATORY_WARNING


@need
def test_population_summary_is_measured_full_dataset():
    summ = L.profile_summary()
    assert summ["n_spectra"] == 3056640 and sum(summ["status_counts"].values()) == 3056640
