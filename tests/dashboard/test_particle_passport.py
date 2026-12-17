"""Particle passports: identifiers, append-only reviews, and consistency with the particle records."""

import json
import os
from pathlib import Path

import numpy as np
import pytest
from conftest import DASH, ROOT

BUNDLE = Path(os.environ.get("FTIR_TEST_GOLD_BUNDLE", ROOT / "data/gold/dashboard_bundle_gold"))
needs_bundle = pytest.mark.skipif(not (BUNDLE / "data/.cache/particles.parquet").exists(),
                                  reason="local particle dataset not present")  # fmt: skip


def test_passport_id_roundtrip():
    from data import particle_loader as P

    pid = P.passport_id("260407_Bilanhlolo_at_Blue_Lagoon1", 3, 17)
    assert pid == "260407_Bilanhlolo_at_Blue_Lagoon1-R03-P0017"
    assert P.parse_passport_id(pid) == ("260407_Bilanhlolo_at_Blue_Lagoon1", 3, 17)
    assert P.parse_passport_id("not an id") is None


def test_reviews_are_append_only(tmp_path, monkeypatch):
    monkeypatch.setenv("FTIR_WORKSPACE_DIR", str(tmp_path))
    from components import workspace_store as W

    assert W.current_status("X-R01-P0001") == "Not reviewed"
    W.add_review("X-R01-P0001", "Disputed", "spectrum looks saturated", "Reviewer A")
    W.add_review("X-R01-P0001", "Confirmed", "re-checked", "Reviewer B")
    lines = (tmp_path / "particle_reviews.jsonl").read_text().splitlines()
    assert [json.loads(x)["status"] for x in lines] == [
        "Disputed",
        "Confirmed",
    ]  # history kept, nothing rewritten
    assert W.current_status("X-R01-P0001") == "Confirmed"
    assert len(W.reviews("X-R01-P0001")) == 2


def test_review_needs_author_and_known_status(tmp_path, monkeypatch):
    monkeypatch.setenv("FTIR_WORKSPACE_DIR", str(tmp_path))
    from components import workspace_store as W

    with pytest.raises(ValueError):
        W.add_review("X-R01-P0001", "Confirmed", "", "  ")
    with pytest.raises(ValueError):
        W.add_review("X-R01-P0001", "Probably fine", "", "Reviewer A")
    assert not (tmp_path / "particle_reviews.jsonl").exists()


@needs_bundle
def test_top_candidate_matches_assigned_polymer(monkeypatch):
    monkeypatch.setenv("GOLD_PARTICLE_DIR", str(BUNDLE / "data"))
    from data import particle_loader as P

    P.particles.cache_clear()
    d = P.particles()
    sample = d[d["polymer"].notna() & ~d["failed"].astype(bool)].sample(150, random_state=7)
    for r in sample.itertuples(index=False):
        c = P.candidates(r.location, r.sample, r.region, r.particle_id)
        assert len(c), (r.sample, r.region, r.particle_id)
        assert c["polymer"].iloc[0] == r.polymer
        assert np.isclose(c["probability"].iloc[0], r.polymer_confidence)
        assert (np.diff(c["probability"].to_numpy()) <= 0).all()  # sorted, highest first


@needs_bundle
def test_positions_fall_inside_their_image(monkeypatch):
    monkeypatch.setenv("GOLD_PARTICLE_DIR", str(BUNDLE / "data"))
    from data import particle_loader as P

    pos = P.positions()
    assert (
        (pos["cx"] >= 0)
        & (pos["cx"] <= pos["coco_w"])
        & (pos["cy"] >= 0)
        & (pos["cy"] <= pos["coco_h"])
    ).all()


def _app(monkeypatch, tmp_path):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("GOLD_PARTICLE_DIR", str(BUNDLE / "data"))
    monkeypatch.setenv("FTIR_BUNDLE_DIR", str(BUNDLE / "enhancements"))
    monkeypatch.setenv("FTIR_WORKSPACE_DIR", str(tmp_path))
    at = AppTest.from_file(str(DASH / "app.py"), default_timeout=240)
    at.session_state["page"] = "Particle Explorer"
    return at


@needs_bundle
def test_explorer_opens_requested_particle(monkeypatch, tmp_path):
    at = _app(monkeypatch, tmp_path)
    at.session_state["px_location"] = "Platte_River"
    at.run()
    assert not at.exception, [str(e.value) for e in at.exception]
    sample, region, part = (
        at.session_state["px_sample"],
        at.session_state["px_region"],
        at.session_state["px_particle"],
    )
    from data import particle_loader as P

    expected = P.passport_id(sample, region, part)
    assert any(expected in m.value for m in at.markdown)  # the passport shows the selected particle


@needs_bundle
def test_search_by_identifier(monkeypatch, tmp_path):
    from data import particle_loader as P

    monkeypatch.setenv("GOLD_PARTICLE_DIR", str(BUNDLE / "data"))
    r = P.particles().iloc[1234]
    pid = P.passport_id(r["sample"], r["region"], r["particle_id"])
    at = _app(monkeypatch, tmp_path)
    at.run()
    at.text_input(key="px_search").input(pid).run()
    assert not at.exception, [str(e.value) for e in at.exception]
    assert (at.session_state["px_sample"], at.session_state["px_region"], at.session_state["px_particle"]) == (
        r["sample"], int(r["region"]), int(r["particle_id"]))  # fmt: skip


@pytest.mark.parametrize("cd", [17, [17], (17,), {"0": 17}, {"0": [17]}, [[17]]])
def test_map_click_accepts_every_customdata_shape(cd, monkeypatch):
    from types import SimpleNamespace

    from views import particle_explorer as X

    fake = SimpleNamespace(session_state={X.K_MAP: {"selection": {"points": [{"customdata": cd}]}}})
    monkeypatch.setattr(X, "st", fake)
    X._on_map_select()
    assert fake.session_state[X.K_PART] == 17


@pytest.mark.parametrize("ev", [None, {}, {"selection": {"points": []}}, {"selection": {"points": [{"x": 1}]}},
                                {"selection": {"points": [{"customdata": {}}]}}])  # fmt: skip
def test_map_click_never_raises(ev, monkeypatch):
    from types import SimpleNamespace

    from views import particle_explorer as X

    fake = SimpleNamespace(session_state={X.K_MAP: ev})
    monkeypatch.setattr(X, "st", fake)
    X._on_map_select()
    assert X.K_PART not in fake.session_state


@needs_bundle
def test_similarity_index_covers_every_particle_spectrum(monkeypatch, tmp_path):
    monkeypatch.setenv("GOLD_PARTICLE_DIR", str(BUNDLE / "data"))
    monkeypatch.setenv("FTIR_WORKSPACE_DIR", str(tmp_path))
    from data import similarity as S

    idx, meta, stats = S.load_or_build()
    assert stats["non_finite"] == 0
    assert stats["indexed"] + stats["without_particle_record"] == stats["spectra_in_packs"]
    assert len(meta) == idx.X.shape[0] == stats["indexed"]
    for i in (0, 5000, len(meta) - 1):  # a spectrum's best match is itself
        top, _ = idx.top(idx.X[i], "pearson", 1)
        assert top[0] == i
    idx2, meta2, _ = S.load_or_build()  # second call reads the cache and gives identical results
    assert np.array_equal(np.asarray(idx2.X[123]), np.asarray(idx.X[123]))


@needs_bundle
def test_find_similar_from_passport_opens_similarity_page(monkeypatch, tmp_path):
    at = _app(monkeypatch, tmp_path)
    at.run()
    at.button(key="px_similar").click().run()
    assert not at.exception, [str(e.value) for e in at.exception]
    assert at.session_state["page"] == "Spectral Similarity"
    assert any("Query:" in m.value and "Particle" in m.value for m in at.markdown)
