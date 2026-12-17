"""Gavin dashboard rules (port of commit 310f7e8): unit behaviour + full parity when a checkout is present.

Set GAVIN_REPO=/path/to/microplastic-dashboard-v4 to run the parity test against his computed outputs.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ftir_platform.gavin import rules as R

ROOT = Path(__file__).resolve().parents[1]


def test_classification_rules():
    raw = pd.DataFrame({
        "region": [1, 1, 1, 2], "run": [1, 2, 3, 1], "failed": [False, True, False, False],
        "signal_dropped": [False, False, True, None], "Polyethylene": [0.7, 0.9, 0.2, np.nan],
        "Polypropylene": [0.3, 0.1, 0.8, np.nan], "Sand": [0.0, 0.0, 0.0, np.nan],
        "interpretable": [0.9, np.nan, 0.4, 0.6], "noisy": [0.1, np.nan, 0.6, 0.4],
    })  # fmt: skip
    c = R.classify_polymers(raw)
    assert c.polymer.tolist()[:3] == ["PE", "PE", "PP"] and pd.isna(c.polymer.iloc[3])
    assert c.failed.tolist() == [False, True, True, False]  # signal_dropped folds into failed
    assert c.quality_available.tolist() == [True, False, True, True]
    assert pd.isna(c.is_plastic.iloc[3]) and bool(c.is_plastic.iloc[0])


def test_non_plastic_bucket_and_pla():
    raw = pd.DataFrame(
        {"region": [1, 1], "run": [1, 2], "Sand": [0.9, 0.1], "Polylactic acid": [0.1, 0.9]}
    )
    c = R.classify_polymers(raw)
    assert c.polymer.tolist() == [R.NON_PLASTIC_LABEL, "PLA"] and c.is_plastic.tolist() == [
        False,
        True,
    ]


def test_prediction_file_selection_tiers():
    name, tier = R.select_prediction_name(
        ["S_preds.csv"], ["S_preds_current.csv", "S_preds_v3.csv"]
    )
    assert name == "preds/S_preds_current.csv" and tier.startswith("preds_current")
    assert (
        R.select_prediction_name(["a_preds+shift+bkgd_sub_x.csv", "a_preds.csv"], [])[1]
        == "preds+shift+bkgd_sub"
    )
    with pytest.raises(ValueError):
        R.select_prediction_name(["a_preds.csv", "b_preds.csv"], [])


def test_shape_metrics_square():
    coco = {
        "annotations": [{"id": 1, "area": 100.0, "segmentation": [[0, 0, 10, 0, 10, 10, 0, 10]]}]
    }
    f, amb = R.region_shape_metrics(coco, 1, (2.0, 2.0))
    row = f.iloc[0]
    assert amb == 0 and row.area_um2 == 400.0 and row.perimeter_um == pytest.approx(80.0)
    assert row.aspect_ratio == pytest.approx(1.0) and row.circularity == pytest.approx(np.pi / 4)
    assert row.feret_max_um == pytest.approx(np.hypot(20, 20))


def test_tile_boundary_duplicates_dropped():
    anns = [{"id": 1, "area": 5}, {"id": 1, "area": 7}, {"id": 2, "area": 3}, {"id": 2, "area": 3}]
    kept, amb = R.dedup_tile_boundary_annotations(anns)
    assert amb == 1 and [a["id"] for a in kept] == [2]


def test_mass_and_calibration_rules():
    assert R.sample_mass_kg("Payette", "x") == 0.1
    assert R.sample_mass_kg("L7", "260724_CR_Combined-L7B") == pytest.approx(3.5 * 0.907185)
    y = "- optical_imaging:\n    img_dx: 1277.48\n    img_dy: 940.44\n    img_px: 610\n    img_py: 450\n"
    assert R.read_pixel_calibration(y) == pytest.approx((1277.48 / 610, 940.44 / 450))
    assert R.read_pixel_calibration(None) == (R.FALLBACK_UM_PER_PX_X, R.FALLBACK_UM_PER_PX_Y)


def test_shape_classes_and_rerun_flags():
    ar = pd.Series([1.0, 1.6, 3.2, 1.1, np.nan])
    circ = pd.Series([0.9, 0.9, 0.5, 0.5, 0.9])
    sc = R.shape_class(ar, circ)
    assert sc.tolist()[:4] == ["Round/compact", "Elongated", "Fiber-like", "Irregular"] and pd.isna(
        sc.iloc[4]
    )
    s = pd.DataFrame({"n_particles": [10, 100, 100], "pct_quality_scored": [100.0, 10.0, 80.0],
                      "pct_interpretable": [90.0, np.nan, 40.0]})  # fmt: skip
    f = R.rerun_flags(s)
    assert f.any_flag.tolist() == [True, True, True]
    assert f.rerun_reasons.tolist()[2] == "< 50% interpretable"


@pytest.mark.skipif(
    not os.environ.get("GAVIN_REPO"), reason="set GAVIN_REPO to a checkout of the pinned commit"
)
def test_full_parity_with_gavin_outputs(tmp_path):
    out = tmp_path / "parity.json"
    subprocess.run([sys.executable, str(ROOT / "scripts/gavin_parity.py"), os.environ["GAVIN_REPO"], str(out)],  # noqa: S603
                   check=True, capture_output=True)  # fmt: skip
    rep = json.loads(out.read_text())
    assert rep["total_mismatches"] == {"classification": 0, "shape_metrics": 0, "sample_summary": 0}
    assert rep["classification"]["matched_rows"] == rep["reference_rows"]
