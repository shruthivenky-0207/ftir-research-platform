"""Preprocessing sandbox: validation, numerical stability, peak preservation, ranking, threshold sensitivity, export."""

import json

import numpy as np
import pytest
from intelligence import calculation_engine as E
from intelligence import preprocessing_sandbox as P

from ftir_platform.gold.configuration import QCConfig

TILE = "eb4f09c680ad5f1718a7ab97b88a1e46e75b10cdc2abb938e718f7d59a611c93"


@pytest.fixture(scope="module")
def tile():
    return E.tile_set(TILE)


def test_trial_gold_config_id_reproduced():
    assert (
        P.make_config("x", "asls", 1e6, 0.001, "none", 7, 2, "l2").config_id == "425dbee2f7294d6f"
    )


@pytest.mark.parametrize("kw", [dict(smoothing="savgol", window=8), dict(smoothing="savgol", window=7, polyorder=6),
                                dict(smoothing="savgol", window=3), dict(baseline="asls", p=0.7), dict(normalization="max")])  # fmt: skip
def test_invalid_combinations_rejected(kw):
    with pytest.raises(ValueError):
        P.make_config(**kw)


@pytest.mark.parametrize("b", ["none", "asls", "rubberband"])
@pytest.mark.parametrize("sm", ["none", "savgol"])
@pytest.mark.parametrize("n", ["none", "l2", "snv"])
def test_every_valid_combination_is_finite_and_non_destructive(tile, b, sm, n):
    y = np.asarray(tile.spectra[300])
    before = y.copy()
    r = P.run(y, tile.axis, P.make_config("t", b, 1e6, 0.001, sm, 11, 3, n))
    assert np.isfinite(r.final).all() and np.isfinite(r.baseline).all()
    assert np.array_equal(np.asarray(tile.spectra[300]), before)
    if n == "l2":
        assert np.linalg.norm(r.final) == pytest.approx(1.0)
    if n == "snv":
        assert r.final.mean() == pytest.approx(0.0, abs=1e-9) and r.final.std() == pytest.approx(
            1.0
        )


def test_identity_config_preserves_every_peak(tile):
    y = np.asarray(tile.spectra[300], float)
    r = P.run(y, tile.axis, P.make_config("id", "none", normalization="none"))
    pp = r.preservation
    assert pp["matched"] == pp["n_peaks_raw"] and pp["lost"] == 0 and pp["max_shift_cm1"] == 0.0


def test_missing_values_refused(tile):
    y = np.asarray(tile.spectra[0], float).copy()
    y[5] = np.nan
    with pytest.raises(ValueError):
        P.run(y, tile.axis, P.make_config())


def test_peak_table_consistent_with_preservation(tile):
    r = P.run(
        tile.spectra[300],
        tile.axis,
        P.make_config("sg", smoothing="savgol", window=11, polyorder=3),
    )
    t = P.peak_table(r, tile.axis)
    assert sum(1 for x in t if x["status"] == "kept") == r.preservation["matched"]
    assert sum(1 for x in t if x["status"] == "lost") == r.preservation["lost"]
    assert sum(1 for x in t if x["status"] == "new") == r.preservation["new"]


def test_compare_configs_ranking_deterministic(tile):
    cfgs = [
        P.make_config("A"),
        P.make_config("B", "rubberband"),
        P.make_config("C", smoothing="savgol", window=11, polyorder=3),
    ]
    a = P.compare_configs(tile.spectra[300], tile.axis, cfgs)
    b = P.compare_configs(tile.spectra[300], tile.axis, list(reversed(cfgs)))
    assert [x["config_id"] for x in a] == [x["config_id"] for x in b] and [
        x["rank"] for x in a
    ] == [1, 2, 3]


def test_threshold_sensitivity_matches_tile_qc(tile):
    rows = P.threshold_sensitivity(tile.spectra, tile.axis, [2.0, 2.5, 3.0])
    for r in rows:
        st = E.tile_qc(TILE, QCConfig(high_ab_threshold=r["high_ab_threshold"]))[0]
        assert {k: r[k] for k in ("ELIGIBLE", "WARNING", "EXCLUDED", "INVALID")} == E.status_counts(
            st
        )
    assert rows[0]["WARNING"] >= rows[1]["WARNING"] >= rows[2]["WARNING"]


def test_full_population_refuses_threshold_it_was_not_measured_at():
    with pytest.raises(ValueError):
        E.population_tile_qc(QCConfig(high_ab_threshold=2.0))
    above, total = E.population_above(2.5)
    assert (above, total) == (200_925, 3_056_640)  # equals Silver flag AB_ABOVE_2_5 count


def test_export_contains_config_lineage_and_label(tile):
    r = P.run(tile.spectra[300], tile.axis, P.make_config())
    doc = json.loads(P.export_document(r, tile.axis, {"tile_sha256": TILE, "spectrum_id": "x"}))
    assert doc["config_id"] == r.config.config_id and doc["lineage"]["tile_sha256"] == TILE
    assert "not laboratory-approved" in doc["label"] and len(doc["processed"]) == 882
