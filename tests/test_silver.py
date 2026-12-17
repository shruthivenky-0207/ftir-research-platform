"""Silver transformation tests on REAL files (skipped if samples are absent)."""

from pathlib import Path

import numpy as np
import pytest

from ftir_platform.opus import parse_opus
from ftir_platform.silver import UNIFIED_FIELDS, tile_to_records

S = Path(__file__).resolve().parents[1] / "data" / "samples"
TILE, TRUNC = S / "RN0706-5_Rep1_reg11_0.0", S / "RN0706-11_Rep1_reg1_13.0"
need = pytest.mark.skipif(not TILE.exists(), reason="real samples not present")


@need
def test_records_shape_and_schema():
    recs = tile_to_records(TILE.read_bytes(), "x/reg11_0.0")
    kinds = [r["record_type"] for r in recs]
    assert kinds.count("tile") == 1 and kinds.count("spectrum") == 1024
    assert all(list(r) == UNIFIED_FIELDS for r in recs)
    tile = recs[0]
    assert tile["sample_name"] == "RN0706-5_Rep1_reg11_0" and tile["instrument"] == "LUMOS-II"
    assert tile["resolution_cm1"] == 8.0 and tile["npx"] == tile["npy"] == 32


@need
def test_values_unaltered():
    content = TILE.read_bytes()
    t = parse_opus(content)
    recs = [r for r in tile_to_records(content, "p") if r["record_type"] == "spectrum"]
    for i in (0, 517, 1023):
        r = recs[i]
        assert np.array_equal(np.array(r["absorbance"], dtype="f4"), t.channels["AB"][i])
        assert np.array_equal(
            np.array(r["sample_single_channel"], dtype="f4"), t.channels["ScSm"][i]
        )
        assert (r["pixel_row"], r["pixel_col"]) == divmod(i, 32)
        assert r["cube_row"] == 31 - r["pixel_row"]


@need
def test_deterministic_and_duplicate_safe():
    c = TILE.read_bytes()
    a = tile_to_records(c, "path/A.0")
    b = tile_to_records(c, "path/B.0")  # same bytes at another path
    ids_a = [r["spectrum_id"] for r in a if r["record_type"] == "spectrum"]
    ids_b = [r["spectrum_id"] for r in b if r["record_type"] == "spectrum"]
    assert ids_a == ids_b  # identity is content-derived -> MERGE cannot double-insert
    assert len(set(ids_a)) == 1024


@pytest.mark.skipif(not TRUNC.exists(), reason="real truncated sample not present")
def test_truncated_goes_to_quarantine():
    recs = tile_to_records(TRUNC.read_bytes(), "x/reg1_13.0")
    assert len(recs) == 1 and recs[0]["record_type"] == "quarantine"
    assert recs[0]["quarantine_code"] == "NO_SPECTRAL_DATA" and recs[0]["file_length"] == 4096
