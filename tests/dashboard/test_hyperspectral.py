"""Hyperspectral geometry: pixel-to-spectrum accuracy, ROI boundaries/statistics, neighbourhoods, missing pixels."""

import numpy as np
import pandas as pd
import pytest
from data.spectral_adapter import SpectralSet
from intelligence import calculation_engine as E
from intelligence import hyperspectral as H

TILE = "eb4f09c680ad5f1718a7ab97b88a1e46e75b10cdc2abb938e718f7d59a611c93"
AXIS = np.linspace(3996.36, 1199.86, 882)


def grid_set(
    rows=5, cols=6, drop=()
):  # TEST FIXTURE: value = 10*row + col at every point (synthetic, labelled)
    pts = [(r, c) for r in range(rows) for c in range(cols) if (r, c) not in drop]
    rng = np.random.default_rng(1)
    order = rng.permutation(len(pts))  # records deliberately shuffled
    pts = [pts[k] for k in order]
    Y = np.array([np.full(882, 10.0 * r + c) for r, c in pts])
    meta = pd.DataFrame({"pixel_row": [r for r, _ in pts], "pixel_col": [c for _, c in pts], "tile": "fixture",
                         "spectrum_id": [f"s{r}_{c}" for r, c in pts]})  # fmt: skip
    return SpectralSet("fixture", AXIS, Y, meta, "SYNTHETIC_FIXTURE", "absorbance")


def test_pixel_lookup_uses_coordinates_not_record_order():
    s = grid_set()
    g = H.index_grid(s)
    for r, c in [(0, 0), (4, 5), (2, 3)]:
        assert s.spectra[g[r, c], 0] == 10 * r + c
        assert E.pixel_index(s, r, c) == g[r, c]


def test_real_pixel_to_spectrum_matches_source_row():
    s = E.tile_set(TILE)
    i = E.pixel_index(s, 12, 24)
    assert (int(s.meta.pixel_row[i]), int(s.meta.pixel_col[i])) == (12, 24)
    assert int(s.meta.pixel_index[i]) == 12 * 32 + 24  # FPA order row-major, as decoded in Silver


def test_roi_clipped_and_inclusive():
    s = grid_set()
    idx, roi, unmeasured = H.roi_indices(s, H.ROI(3, 9, -2, 1))  # beyond the image on two sides
    assert roi == H.ROI(3, 4, 0, 1) and len(idx) == 4 and unmeasured == 0
    assert sorted(s.spectra[idx, 0]) == [30, 31, 40, 41]


def test_roi_reports_missing_pixels_without_filling():
    s = grid_set(drop={(0, 0), (0, 1)})
    idx, roi, unmeasured = H.roi_indices(s, H.ROI(0, 1, 0, 1))
    assert len(idx) == 2 and unmeasured == 2


def test_roi_statistics_exact():
    s = grid_set()
    idx, _, _ = H.roi_indices(s, H.ROI(0, 1, 0, 1))  # values 0, 1, 10, 11
    g = H.group_stats(s, idx)
    assert (
        g["n_complete"] == 4
        and g["mean_abs"] == pytest.approx(5.5)
        and g["median"][0] == pytest.approx(5.5)
    )
    assert g["std"][0] == pytest.approx(np.std([0, 1, 10, 11], ddof=1))


@pytest.mark.parametrize("size,expected", [(3, 3), (5, 8), (7, 15)])
def test_neighbourhood_corner_boundaries(size, expected):
    s = grid_set()
    nb, missing = H.neighbourhood(s, 0, 0, size)
    assert len(nb) == expected and len(nb) + missing == size * size - 1
    assert all(s.spectra[j, 0] != 0 for j in nb)  # centre excluded


def test_neighbourhood_interior_and_invalid_size():
    s = grid_set()
    nb, missing = H.neighbourhood(s, 2, 2, 3)
    assert sorted(s.spectra[nb, 0]) == [11, 12, 13, 21, 23, 31, 32, 33] and missing == 0
    with pytest.raises(ValueError):
        H.neighbourhood(s, 2, 2, 4)


def test_compare_to_group_difference():
    s = grid_set()
    i = E.pixel_index(s, 2, 2)
    nb, _ = H.neighbourhood(s, 2, 2, 3)
    c = H.compare_to_group(s, i, nb)
    assert (
        c["defined"]
        and c["reference"][0] == pytest.approx(22.0)
        and c["rms_diff"] == pytest.approx(0.0)
    )


def test_no_coordinates_rejected():
    s = grid_set()
    s2 = SpectralSet(
        "x",
        AXIS,
        np.asarray(s.spectra),
        s.meta.drop(columns=["pixel_row", "pixel_col"]),
        "SYNTHETIC_FIXTURE",
        "absorbance",
    )
    with pytest.raises(ValueError):
        H.index_grid(s2)
