"""[1][2][4][13][15] Local loading on REAL project files (skipped if the local pilot is absent)."""

import numpy as np
import pytest
from data import local_loader as L
from data.spectral_adapter import SpectralSet

need = pytest.mark.skipif(not L.PILOT.exists(), reason="local pilot extract not present")


def test_01_app_modules_import():
    import importlib

    for m in ("components.charts", "components.filters", "components.metrics", "data.local_loader",
              "data.sample_validator", "views.sample_overview", "views.spectral_explorer", "views.spatial_explorer",
              "views.quality_control", "views.preprocessing_comparison", "views.sample_upload", "views.data_provenance"):  # fmt: skip
        importlib.import_module(m)


@need
def test_02_local_real_tile_loads():
    idx = L.pilot_index()
    assert len(idx) == 36864 and idx.source_sha256.nunique() == 36
    s = L.load_pilot_tile(idx.source_sha256.iloc[0])
    assert s.n == 1024 and s.spectra.shape == (1024, 882)
    assert s.provenance == "VERIFIED_REAL" and s.value_kind == "absorbance"


@need
def test_04_axis_handling():
    s = L.load_pilot_tile(L.pilot_index().source_sha256.iloc[0])
    a = s.axis_summary()
    assert a["order"] == "descending" and a["n_points"] == 882
    assert a["max_cm1"] == pytest.approx(3996.3595, abs=1e-3) and a["min_cm1"] == pytest.approx(
        1199.8601, abs=1e-3
    )


@need
def test_13_original_data_unchanged():
    idx = L.pilot_index()
    s = L.load_pilot_tile(idx.source_sha256.iloc[0])
    with pytest.raises(ValueError):
        s.spectra[0, 0] = 0.0  # read-only arrays: views cannot alter measurements
    before = np.array(s.spectra)
    from views.preprocessing_comparison import preview

    preview(s.spectra[5], s.axis, "AsLS", 1e6, 0.001, "L2")
    assert np.array_equal(before, s.spectra, equal_nan=True)


def test_15_synthetic_clearly_labelled():
    import pandas as pd

    s = SpectralSet("fixture", np.linspace(4000, 1000, 20), np.ones((1, 20)), pd.DataFrame({"spectrum_id": ["x"]}),
                    "SYNTHETIC_FIXTURE", "unknown")  # fmt: skip
    assert s.is_synthetic and "NOT laboratory data" in s.provenance_label
    text = (
        (L.ROOT / "dashboard/demo_samples/SYNTHETIC_FIXTURE_not_lab_data.csv")
        .read_text()
        .splitlines()[0]
    )
    assert "SYNTHETIC" in text and "NOT LABORATORY DATA" in text
