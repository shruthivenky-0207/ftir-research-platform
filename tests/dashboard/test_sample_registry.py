"""Sample Registry: lookup, aliases, unknown/ambiguous ids, missing metadata, filename clues, provenance."""

import pandas as pd
import pytest
from intelligence import calculation_engine as E
from intelligence.sample_registry import (
    CLUE,
    UNKNOWN,
    VERIFIED,
    build_registry,
    parse_folder,
    upload_record,
)


def _inv(paths):  # TEST FIXTURE: synthetic inventory rows (file paths only, no spectra)
    return pd.DataFrame({"relative_path": paths, "extension": [("." + p.rsplit(".", 1)[-1]) for p in paths],
                         "modified_time": ["2026-10-01T00:00:00Z"] * len(paths)})  # fmt: skip


@pytest.fixture(scope="module")
def reg():
    return E.registry()


def test_lookup_by_id_folder_and_instrument_alias(reg):
    a = reg.get("261008")
    assert a is reg.get("261008_RN0706-5_Rep1") is reg.get("RN0706-5_Rep1")
    assert a.display_name == "Sample 261008 (RN0706-5 · Rep1)"
    assert len(a.tiles) == 471 and a.expected_opus_files == 471


def test_unknown_sample_returns_none_not_a_guess(reg):
    assert reg.get("999999") is None and reg.resolve("26100") == []


def test_original_identifier_preserved_exactly(reg):
    r = reg.get("261005")
    assert r.folder == "261005_RN0706-4_Snake_after_Boise_Owytee_Rep2"  # spelling kept as stored
    desc = [f for f in r.facts if f.field == "Descriptive text in folder name"][0]
    assert desc.status == CLUE  # never promoted to verified location


def test_id_not_interpreted_as_date(reg):
    meaning = [f for f in reg.get("261008").facts if f.field == "Meaning of the identifier"][0]
    assert meaning.status == UNKNOWN and "not interpreted as a date" in meaning.value


def test_missing_metadata_is_marked_unknown(reg):
    for r in reg.all():
        for field in ("Sample type", "Collection location", "Collection date"):
            f = [x for x in r.facts if x.field == field][0]
            assert f.status == UNKNOWN


def test_verified_instrument_metadata_from_real_opus(reg):
    r = reg.get("261008")
    assert any(
        f.field == "Instrument" and f.value == "LUMOS-II" and f.status == VERIFIED for f in r.facts
    )


def test_duplicate_numeric_ids_are_ambiguous():
    inv = _inv(["123456_RN0001-1_Rep1/a.csv", "123456_RN0001-2_Rep1/b.csv"])
    reg = build_registry(inv, pd.DataFrame(), {}, None, {})
    assert reg.get("123456") is None  # ambiguous -> no silent pick
    assert len(reg.resolve("123456")) == 2  # both candidates are shown, none is picked
    assert reg.get("123456_RN0001-1_Rep1").ambiguous_with == ["123456_RN0001-2_Rep1"]


def test_unsupported_filename_pattern_gives_no_clues():
    assert parse_folder("weird folder name") == {
        "num": "weird folder name",
        "field": None,
        "desc": None,
        "rep": None,
    }
    reg = build_registry(_inv(["notasample/x.txt"]), pd.DataFrame(), {}, None, {})
    r = reg.all()[0]
    assert not [f for f in r.facts if f.status == CLUE]


def test_sample_without_silver_tiles_has_no_provenance_stages_beyond_bronze():
    reg = build_registry(
        _inv(["111111_RN0001-1_Rep1/x.hdf5"]), pd.DataFrame(), {}, None, {}, ("111111_",)
    )
    r = reg.get("111111")
    assert (
        r.tiles == []
        and "Silver (decoded spectra)" not in r.stages
        and r.gold_status.startswith("Excluded")
    )


def test_search_tile_and_issue(reg):
    assert any(h.tile_id and h.text == "RN0706-5_Rep1_reg4_7.0" for h in reg.search("reg4_7"))
    assert {h.sample_id for h in reg.search("truncated")} == {"261009"}


def test_upload_record_is_temporary_and_unclassified():
    r = upload_record("x.csv", 5, "csv", "ab" * 32, "absorbance")
    assert (
        r.sample_id.startswith("upload:")
        and "polymer identification is not available" in r.limitations[-1]
    )
