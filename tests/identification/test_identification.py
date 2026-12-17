"""Phase 5 software-correctness tests.

ALL references here are SYNTHETIC TEST FIXTURES (Gaussian bands, material names prefixed
FIXTURE_). They are not polymer spectra and the results say NOTHING about real identification
accuracy. Numbers in [] map to the Phase 5 required test list.
"""

import json
import socket
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from ftir_platform.identification.configuration import MatchingConfig
from ftir_platform.identification.reference_library import (
    Reference,
    ReferenceError,
    ReferenceLibrary,
    production_library,
    validate_reference,
)
from ftir_platform.identification.spectral_matching import _pair_scores, score_matrix, top_k
from ftir_platform.identification.unknown_detection import (
    SCORE_SEMANTICS,
    identify,
    material_scores,
)

AXIS = np.linspace(3996.3595174737193, 1199.860125182737, 882)  # the real Silver grid


def bands(*centers, width=15.0, axis=AXIS):
    y = np.zeros_like(axis)
    for c, h in centers:
        y += h * np.exp(-0.5 * ((axis - c) / width) ** 2)
    return y + 0.01


def fx(ref_id, material, centers, category="polymer", **kw):
    d = dict(ref_id=ref_id, material=material, category=category, wavenumbers=AXIS.copy(),
             intensities=bands(*centers), mode="absorbance", technique="synthetic",
             source="unit-test fixture", license="test-only", is_test_fixture=True)  # fmt: skip
    d.update(kw)
    return Reference(**d)


@pytest.fixture
def lib():
    return ReferenceLibrary([
        fx("F-A-1", "FIXTURE_A", [(2900, 1.0), (1700, 0.6)]),
        fx("F-B-1", "FIXTURE_B", [(3300, 0.8), (1550, 0.9)]),
        fx("F-B-2", "FIXTURE_B", [(3300, 0.7), (1560, 0.9)]),
        fx("F-N-1", "FIXTURE_NONPLASTIC", [(3400, 1.0), (1640, 0.5)], category="nonplastic"),
    ], name="unit-fixtures")  # fmt: skip


ENG = MatchingConfig(min_score=0.9, min_margin=0.02, name="engineering-test-thresholds")


def test_01_valid_reference_accepted(lib):
    assert len(lib) == 4 and len(lib.version) == 16
    assert all(m["is_test_fixture"] and m["checksum"] for m in lib.manifest())


def test_02_missing_label_rejected():
    with pytest.raises(ReferenceError) as e:
        validate_reference(fx("x", "  ", [(2900, 1)]))
    assert e.value.code == "MISSING_LABEL"


def test_03_nonfinite_reference_rejected():
    y = bands((2900, 1))
    y[10] = np.nan
    with pytest.raises(ReferenceError) as e:
        validate_reference(fx("x", "FIXTURE_A", [(2900, 1)], intensities=y))
    assert e.value.code == "NONFINITE_VALUES"


def test_03b_other_invalid_references():
    for kw, code in [({"wavenumbers": np.array([]), "intensities": np.array([])}, "EMPTY_SPECTRUM"),
                     ({"intensities": np.ones(10)}, "INCONSISTENT_DIMENSIONS"),
                     ({"wavenumbers": np.r_[AXIS[:5], AXIS[4], AXIS[6:]]}, "DUPLICATE_AXIS"),
                     ({"license": ""}, "INVALID_SOURCE_METADATA"), ({"mode": "raman"}, "INVALID_MODE")]:  # fmt: skip
        with pytest.raises(ReferenceError) as e:
            validate_reference(fx("x", "FIXTURE_A", [(2900, 1)], **kw))
        assert e.value.code == code


def test_04_incompatible_grid_and_mode_detected():
    narrow = fx("F-narrow", "FIXTURE_A", [(2000, 1)], wavenumbers=np.linspace(2100, 1900, 60),
                intensities=np.ones(60))  # fmt: skip
    trans = fx("F-T", "FIXTURE_A", [(2900, 1)], mode="transmittance")
    lib = ReferenceLibrary([narrow, trans], name="incompatible")
    mat, kept, rejected = lib.aligned_matrix(AXIS, "absorbance", np.ones(882, bool), 200)
    assert kept == [] and dict(rejected) == {
        "F-narrow": "INSUFFICIENT_OVERLAP",
        "F-T": "INCOMPATIBLE_MODE",
    }


def test_05_06_07_metric_values_and_direction():
    x = np.array([[1.0, 2.0, 3.0, 4.0]])
    s = _pair_scores(x, np.array([2.0, 4.0, 6.0, 8.0]))
    assert s["pearson"][0] == pytest.approx(1.0) and s["cosine"][0] == pytest.approx(1.0)
    assert s["sam"][0] == pytest.approx(0.0, abs=1e-7)
    s2 = _pair_scores(x, np.array([4.0, 3.0, 2.0, 1.0]))
    assert s2["pearson"][0] == pytest.approx(-1.0)
    assert s2["cosine"][0] == pytest.approx(20 / 30)
    assert s2["sam"][0] == pytest.approx(np.arccos(20 / 30))  # radians, lower = better


def test_08_constant_spectrum_handled(lib):
    _, dec = identify(
        ["c"], np.full((1, 882), 0.5), AXIS, ["ELIGIBLE"], lib, ENG, engineering_mode=True
    )
    assert dec[0]["state"] == "UNCLASSIFIABLE_QUALITY"


def test_09_zero_norm_handled(lib):
    s = _pair_scores(np.zeros((1, 5)), np.ones(5))
    assert np.isnan(s["cosine"][0]) and np.isnan(s["sam"][0]) and np.isnan(s["pearson"][0])
    _, dec = identify(
        ["z"], np.zeros((1, 882)), AXIS, ["ELIGIBLE"], lib, ENG, engineering_mode=True
    )
    assert dec[0]["state"] == "UNCLASSIFIABLE_QUALITY"


def test_10_identical_spectrum_ranks_first(lib):
    q = lib.refs[0].intensities[None]  # F-A-1 itself
    m, _ = identify(["q"], q, AXIS, ["ELIGIBLE"], lib, ENG, engineering_mode=True)
    for meth in ("pearson", "cosine", "sam"):
        first = [r for r in m if r["method"] == meth and r["rank"] == 1][0]
        assert first["ref_id"] == "F-A-1"


def test_11_deterministic_ranking_with_ties():
    row = np.array([0.8, 0.9, 0.9, np.nan])
    ids = ["r3", "r2", "r1", "r0"]
    assert top_k(row, ids, "pearson", 5) == [2, 1, 0]  # tie broken by ref_id
    assert top_k(np.array([0.3, 0.1, 0.1]), ["a", "c", "b"], "sam", 2) == [2, 1]  # lower better


def test_12_top_k_count(lib):
    m, _ = identify(
        ["q"],
        bands((2900, 1))[None],
        AXIS,
        ["ELIGIBLE"],
        lib,
        MatchingConfig(top_k=2),
        engineering_mode=True,
    )
    assert all(
        sum(1 for r in m if r["method"] == meth) == 2 for meth in ("pearson", "cosine", "sam")
    )
    m5, _ = identify(
        ["q"],
        bands((2900, 1))[None],
        AXIS,
        ["ELIGIBLE"],
        lib,
        MatchingConfig(top_k=10),
        engineering_mode=True,
    )
    assert sum(1 for r in m5 if r["method"] == "pearson") == 4  # fewer refs than K


def test_13_missing_reference_collection_handled():
    prod = production_library()
    assert len(prod) == 0 and not prod.approved_for_identification
    m, dec = identify(["q"], bands((2900, 1))[None], AXIS, ["ELIGIBLE"], prod, ENG)
    assert (
        m == [] and dec[0]["state"] == "UNKNOWN" and dec[0]["rationale"] == ["NO_VALID_REFERENCES"]
    )


def test_14_low_quality_not_classified(lib):
    q = lib.refs[0].intensities[None]
    for st in ("INVALID", "EXCLUDED"):
        m, dec = identify(["q"], q, AXIS, [st], lib, ENG, engineering_mode=True)
        assert dec[0]["state"] == "UNCLASSIFIABLE_QUALITY" and m == []
    q2 = q.copy()
    q2[0, 3] = np.inf
    _, dec = identify(["q"], q2, AXIS, ["ELIGIBLE"], lib, ENG, engineering_mode=True)
    assert dec[0]["state"] == "UNCLASSIFIABLE_QUALITY" and "QUERY_NONFINITE" in dec[0]["rationale"]


def test_15_unknown_logic(lib):
    far = bands((2000, 1.0), (1300, 0.5))[None]  # unlike any fixture
    _, dec = identify(["q"], far, AXIS, ["ELIGIBLE"], lib, ENG, engineering_mode=True)
    assert dec[0]["state"] == "UNKNOWN" and dec[0]["rationale"][0].startswith("BELOW_MIN_SCORE")
    _, dec2 = identify(
        ["q"],
        lib.refs[0].intensities[None],
        AXIS,
        ["ELIGIBLE"],
        lib,
        MatchingConfig(),
        engineering_mode=True,
    )
    assert dec2[0]["state"] == "UNKNOWN" and dec2[0]["rationale"] == [
        "NO_ACCEPTANCE_THRESHOLD_CONFIGURED"
    ]


def test_15b_candidate_requires_approved_library_or_engineering_mode(lib):
    q = lib.refs[0].intensities[None]
    _, dec = identify(["q"], q, AXIS, ["ELIGIBLE"], lib, ENG)  # fixtures, not approved
    assert (
        dec[0]["state"] == "UNKNOWN"
        and "LIBRARY_NOT_APPROVED_FOR_IDENTIFICATION" in dec[0]["rationale"]
    )
    _, dec = identify(["q"], q, AXIS, ["ELIGIBLE"], lib, ENG, engineering_mode=True)
    assert dec[0]["state"] == "CANDIDATE_POLYMER" and dec[0]["material"] == "FIXTURE_A"
    with pytest.raises(ValueError):
        ReferenceLibrary(
            lib.refs, name="x", approved_for_identification=True
        )  # fixtures can't be approved


def test_16_ambiguous_logic(lib):
    mix = (0.5 * lib.refs[0].intensities + 0.5 * lib.refs[1].intensities)[None]  # A/B blend
    _, dec = identify(
        ["q"],
        mix,
        AXIS,
        ["ELIGIBLE"],
        lib,
        MatchingConfig(min_score=0.1, min_margin=0.2),
        engineering_mode=True,
    )
    assert dec[0]["state"] == "AMBIGUOUS"
    assert dec[0]["evidence"]["material_margin"] < 0.2


def test_16b_material_aggregation_no_count_bias():
    refs = [fx(f"F-B-{i}", "FIXTURE_B", [(3300, 1)]) for i in range(10)] + [
        fx("F-A-1", "FIXTURE_A", [(2900, 1)])
    ]
    row = np.array([0.80] * 10 + [0.85])
    ms = material_scores(row, sorted(refs, key=lambda r: r.ref_id)[::1], "pearson")
    # best-per-material: A's single better reference beats B's ten weaker ones
    order = sorted(refs, key=lambda r: r.ref_id)
    ms = material_scores(
        np.array([0.85 if r.material == "FIXTURE_A" else 0.80 for r in order]), order, "pearson"
    )
    assert max(ms, key=ms.get) == "FIXTURE_A" and ms["FIXTURE_B"] == 0.80


def test_17_no_probability_claim(lib):
    m, dec = identify(
        ["q"], lib.refs[0].intensities[None], AXIS, ["ELIGIBLE"], lib, ENG, engineering_mode=True
    )
    blob = json.dumps({"m": m, "d": dec}, default=str).lower()
    assert "probability" not in blob.replace(SCORE_SEMANTICS.lower(), "")
    assert "confidence" not in blob and "%" not in blob
    assert dec[0]["validated"] is False and dec[0]["score_semantics"] == SCORE_SEMANTICS


def test_18_versions_recorded(lib):
    m, dec = identify(
        ["q"], lib.refs[0].intensities[None], AXIS, ["ELIGIBLE"], lib, ENG, engineering_mode=True
    )
    for rec in m + dec:
        assert rec["match_config_id"] == ENG.config_id and rec["library_version"] == lib.version
        assert rec["ident_version"].startswith("ftir_platform.identification/")
    assert MatchingConfig(name="a").config_id == MatchingConfig(name="b").config_id
    assert MatchingConfig(top_k=3).config_id != MatchingConfig(top_k=5).config_id


def test_19_inputs_unchanged(lib):
    q = np.stack([lib.refs[0].intensities, bands((2000, 1))])
    before = q.copy()
    ref_before = [r.intensities.copy() for r in lib.refs]
    identify(["a", "b"], q, AXIS, ["ELIGIBLE", "ELIGIBLE"], lib, ENG, engineering_mode=True)
    score_matrix(q, lib.aligned_matrix(AXIS, "absorbance", np.ones(882, bool), 200)[0], AXIS, ENG)
    assert np.array_equal(q, before)
    assert all(np.array_equal(r.intensities, b) for r, b in zip(lib.refs, ref_before, strict=True))


def test_19b_mask_ranges_applied(lib):
    cfg = MatchingConfig(mask_ranges=((1199.0, 1250.0),))
    _, overlap, _ = score_matrix(
        lib.refs[0].intensities[None],
        lib.aligned_matrix(AXIS, "absorbance", np.ones(882, bool), 200)[0],
        AXIS,
        cfg,
    )
    assert overlap.max() == int(((AXIS < 1199.0) | (AXIS > 1250.0)).sum())


def test_20_no_cloud_writes(lib, monkeypatch):
    def deny(*a, **k):
        raise AssertionError("network access attempted during identification")

    monkeypatch.setattr(socket.socket, "connect", deny)
    identify(
        ["q"], lib.refs[0].intensities[None], AXIS, ["ELIGIBLE"], lib, ENG, engineering_mode=True
    )
    src = "".join(
        p.read_text()
        for p in Path(__file__)
        .resolve()
        .parents[2]
        .joinpath("src/ftir_platform/identification")
        .glob("*.py")
    )
    assert not any(
        t in src for t in ("boto3", "databricks", "s3://", "write_deltalake", "requests")
    )


def test_processing_failure_is_first_class(lib, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("simulated alignment failure")

    monkeypatch.setattr(ReferenceLibrary, "aligned_matrix", boom)
    _, dec = identify(
        ["q"], bands((2900, 1))[None], AXIS, ["ELIGIBLE"], lib, ENG, engineering_mode=True
    )
    assert dec[0]["state"] == "PROCESSING_FAILURE" and dec[0]["retry_eligible"] is True


def test_config_validation():
    for bad in (MatchingConfig(methods=("euclid",)), MatchingConfig(top_k=0),
                MatchingConfig(primary_method="sam", methods=("pearson",)),
                MatchingConfig(mask_ranges=((1300.0, 1200.0),))):  # fmt: skip
        with pytest.raises(ValueError):
            bad.validate()


def test_cli_free_of_side_effects():
    out = subprocess.run([sys.executable, "-c", "import ftir_platform.identification.unknown_detection"],
                         capture_output=True, text=True)  # fmt: skip
    assert out.returncode == 0
