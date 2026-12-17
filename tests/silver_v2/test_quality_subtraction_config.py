"""Enhanced quality rules on KNOWN-GEOMETRY fixtures (synthetic arrays used only as unit-test inputs,
never stored or presented as lab data), subtraction statuses, configuration/versioning."""

from dataclasses import replace

import numpy as np
import pytest

from ftir_platform.silver_v2.config import LAB_DECISIONS, PENDING, SilverV2Config
from ftir_platform.silver_v2.quality import ARTIFACT_CODES, sample_outliers, tile_quality
from ftir_platform.silver_v2.subtraction import (
    COMPUTED,
    INCOMPATIBLE,
    UNAVAILABLE,
    UNSUPPORTED,
    ParticleReference,
    annulus,
    method_for,
    subtract_tile,
)

AX = np.linspace(3996.36, 1199.86, 882)
CFG = SilverV2Config()


def _tile(seed=0, n=16):
    rng = np.random.default_rng(seed)
    rows, cols = np.divmod(np.arange(n * n), n)
    base = 0.05 + 0.01 * np.exp(-(((AX - 2900) / 30) ** 2))
    ab = base + rng.normal(0, 1e-3, (n * n, AX.size))
    rf = np.full_like(ab, 100.0)
    sm = rf / 10**ab
    return ab, sm, rf, rows, cols


def _codes(ab, sm, rf, rows, cols):
    q = tile_quality(ab, sm, rf, AX, rows, cols, CFG.enhanced)
    return q, q["codes"]


def test_inputs_never_modified():
    ab, sm, rf, r, c = _tile()
    copies = [x.copy() for x in (ab, sm, rf)]
    tile_quality(ab, sm, rf, AX, r, c, CFG.enhanced)
    assert all(np.array_equal(a, b) for a, b in zip((ab, sm, rf), copies, strict=True))


def test_clean_tile_has_few_artifacts():
    q, codes = _codes(*_tile())
    assert q["tile"]["artifact_frac"] < 0.02


def test_single_point_spike_flagged_with_location():
    ab, sm, rf, r, c = _tile(1)
    i, j = 100, int(np.argmin(np.abs(AX - 2000)))
    ab[i, j] += 0.05  # 50 sigma, one point
    q, codes = _codes(ab, sm, rf, r, c)
    assert "SPIKE" in codes[i]
    assert q["pixel"]["spike_cm1"][i] == pytest.approx(AX[j])
    assert q["pixel"]["spike_width"][i] <= CFG.enhanced.spike_max_width


def test_spike_below_edge_cutoff_ignored():
    ab, sm, rf, r, c = _tile(2)
    j = int(np.argmin(np.abs(AX - 1220)))  # inside the 1200-1300 low-transmission edge
    ab[50, j] += 0.05
    _, codes = _codes(ab, sm, rf, r, c)
    assert "SPIKE" not in codes[50]


def test_coherent_particle_region_is_not_an_artifact():
    ab, sm, rf, r, c = _tile(3)
    band = (
        0.4 * np.exp(-(((AX - 1720) / 12) ** 2)) + 0.6 * np.exp(-(((AX - 2920) / 25) ** 2)) + 0.05
    )
    patch = (r >= 5) & (r <= 9) & (c >= 5) & (c <= 9)
    ab[patch] += band
    q, codes = _codes(ab, sm, rf, r, c)
    inner = np.where((r >= 6) & (r <= 8) & (c >= 6) & (c <= 8))[0]
    assert all("COHERENT_REGION" in codes[i] for i in inner)
    assert not any(set(codes[i]) & set(ARTIFACT_CODES) for i in inner)


def test_isolated_broadband_offset_is_artifact_but_isolated_band_pixel_is_not():
    ab, sm, rf, r, c = _tile(4)
    i_off, i_band = 3 * 16 + 3, 12 * 16 + 12
    ab[i_off] += 0.05  # offset: no band structure
    ab[i_band] += 0.5 * np.exp(-(((AX - 1720) / 12) ** 2))  # single pixel with a real-looking band
    _, codes = _codes(ab, sm, rf, r, c)
    assert "ISOLATED_BROADBAND" in codes[i_off]
    assert "ISOLATED_OUTLIER" in codes[i_band] and "ISOLATED_BROADBAND" not in codes[i_band]


def test_dead_element_nonfinite_flat():
    ab, sm, rf, r, c = _tile(5)
    sm[10] = 1e-6
    ab[10] = np.log10(rf[10] / sm[10])
    ab[20, 5] = np.nan
    ab[30] = 0.05
    _, codes = _codes(ab, sm, rf, r, c)
    assert "DEAD_ELEMENT" in codes[10] and "NONFINITE" in codes[20] and "FLAT" in codes[30]


def test_stripe_row_detected_and_reported():
    ab, sm, rf, r, c = _tile(6)
    ab[r == 7] += 0.03
    q, codes = _codes(ab, sm, rf, r, c)
    assert q["tile"]["stripe_rows"] == [7]
    assert all("STRIPE_ROW" in codes[i] for i in np.where(r == 7)[0])


def test_sample_outliers_reports_reference_and_insufficiency():
    tiles = [{"sample_id": "S", "group_key": "g", "tile_id": f"t{i}", "artifact_frac": 0.01, "isolated_frac": 0.0,
              "saturated_frac": 0.0, "nonfinite_frac": 0.0, "median_noise_quiet_ab": 1e-3,
              "median_quiet_level_ab": 0.05} for i in range(10)]  # fmt: skip
    tiles[0]["artifact_frac"] = 0.5
    rows = sample_outliers(tiles, CFG.enhanced)
    hit = [x for x in rows if x["tile_id"] == "t0" and x["metric"] == "artifact_frac"][0]
    assert hit["status"] == "OUTLIER" and hit["n_reference"] == 9 and "median" in hit["reason"]
    few = sample_outliers(tiles[:4], CFG.enhanced)
    assert {x["status"] for x in few} == {"INSUFFICIENT_REFERENCE"}


# ------------------------------------------------------------------------------------- subtraction
def test_missing_reference_gives_status_and_no_corrected_result():
    ab, _, _, r, c = _tile()
    out = subtract_tile(ab, r, c, AX, None, CFG.subtraction)
    assert out["status"] == UNAVAILABLE and out["corrected"] is None and out["detail"]


def test_size_gate_matches_bronze_evidence():
    assert (
        method_for(54.93, CFG.subtraction) == "pca_inpaint"
    )  # largest 'small' object in 261009 summary
    assert method_for(55.19, CFG.subtraction) == "flat_annular_mean"  # smallest 'large' object
    assert CFG.subtraction.verified is False and CFG.subtraction.clip_negative_to_zero is None


def test_incompatible_and_unsupported_references():
    ab, _, _, r, c = _tile()
    m = np.zeros((16, 16), bool)
    m[7:9, 7:9] = True
    bad_axis = ParticleReference("ref", m, 80.0, 1, 3, AX[:-1])
    assert subtract_tile(ab, r, c, AX, bad_axis, CFG.subtraction)["status"] == INCOMPATIBLE
    small = ParticleReference("ref", m, 20.0, 1, 3, AX)
    out = subtract_tile(ab, r, c, AX, small, CFG.subtraction)
    assert out["status"] == UNSUPPORTED and out["corrected"] is None


def test_annular_mean_on_known_geometry():
    ab, _, _, r, c = _tile()
    m = np.zeros((16, 16), bool)
    m[7:9, 7:9] = True
    ring = annulus(m, 1, 3)
    assert not (ring & m).any() and ring.sum() == (8 * 8 - 4 * 4)
    ref = ParticleReference("ref", m, 80.0, 1, 3, AX)
    out = subtract_tile(ab, r, c, AX, ref, CFG.subtraction)
    keep = AX >= 1250.0
    exp_bg = ab[ring[r, c]][:, keep].mean(axis=0)
    assert out["status"] == COMPUTED and out["n_background_pixels"] == 48
    assert out["corrected"].shape == (256, keep.sum())
    np.testing.assert_allclose(
        out["corrected"], (ab[:, keep] - exp_bg).astype(np.float32), rtol=0, atol=1e-7
    )


# ------------------------------------------------------------------------------------- config
def test_config_id_stable_and_sensitive():
    assert SilverV2Config().config_id == SilverV2Config().config_id
    assert replace(SilverV2Config(), name="x").config_id == SilverV2Config().config_id  # label only
    changed = replace(SilverV2Config(), enhanced=replace(CFG.enhanced, spike_z=10.0))
    assert changed.config_id != SilverV2Config().config_id


def test_lab_decisions_register_complete_and_pending():
    need = {"water_substrate_handling", "absorbance_thresholds", "baseline_method", "edge_1200_1250_cm1",
            "background_pixels", "vapour_reference", "polymer_library_selection", "upstream_particle_subtraction"}  # fmt: skip
    assert need <= LAB_DECISIONS.keys()
    assert all(
        v["status"] in (PENDING, "BLOCKED_SOURCE_UNAVAILABLE") for v in LAB_DECISIONS.values()
    )


def test_reason_codes_never_contain_polymer_labels():
    from ftir_platform.silver_v2.quality import ALL_CODES

    polymers = {"PE", "PP", "PS", "PET", "PVC", "PA", "PMMA", "PU"}
    assert not any(
        tok in polymers or tok.startswith("POLY") for code in ALL_CODES for tok in code.split("_")
    )
