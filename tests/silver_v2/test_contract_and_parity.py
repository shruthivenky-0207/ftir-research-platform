"""Silver v2 tile contract: exact parity with Silver v1 and the existing detectors on a REAL tile,
pixel orientation against the lab-derived HDF5 cube, NaN preservation, quarantine of a real corrupt file.
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from ftir_platform.opus import parse_opus
from ftir_platform.silver import _qc_flags, tile_to_records
from ftir_platform.silver_v2.baseline import (
    dashboard_score,
    masked_median,
    nanmedian_lastaxis,
    v1_flags,
)
from ftir_platform.silver_v2.config import SilverV2Config
from ftir_platform.silver_v2.tile import UNIFIED_SCHEMA, _list_f32, process_tile, tile_keys

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "data" / "samples"
TILE = SAMPLES / "RN0706-5_Rep1_reg11_0.0"
TRUNCATED = SAMPLES / "RN0706-11_Rep1_reg1_13.0"
CUBE = SAMPLES / "RN0706-5_Rep1_reg11_FPA_trans.hdf5"
PATH = "261008_RN0706-5_Rep1/RN0706-5_Rep1_reg11/FPA_trans/RN0706-5_Rep1_reg11_0.0"
need = pytest.mark.skipif(not TILE.exists(), reason="real sample files not present")


@pytest.fixture(scope="module")
def out():
    return process_tile(TILE.read_bytes(), PATH, SilverV2Config())


@need
def test_batches_match_schema_and_grain(out):
    px, tile = out
    assert px.schema == UNIFIED_SCHEMA and tile.schema == UNIFIED_SCHEMA
    assert px.num_rows == 1024 and tile.num_rows == 1
    assert set(px.column("record_type").to_pylist()) == {"pixel"}
    assert tile.column("record_type")[0].as_py() == "tile"
    assert len(set(px.column("spectrum_id").to_pylist())) == 1024


@need
def test_exact_parity_with_silver_v1(out):
    px, _ = out
    v1 = [r for r in tile_to_records(TILE.read_bytes(), PATH) if r["record_type"] == "spectrum"]
    for col in ("spectrum_id", "pixel_index", "pixel_row", "pixel_col", "cube_row", "qc_flags"):
        assert px.column(col).to_pylist() == [r[col] for r in v1], col
    for col in ("absorbance", "sample_single_channel", "reference_single_channel"):
        a = np.array(px.column(col).to_pylist(), dtype=np.float32)
        b = np.array([r[col] for r in v1], dtype=np.float32)
        assert np.array_equal(a.view(np.uint32), b.view(np.uint32)), col  # bit-identical


@need
def test_v1_flags_vectorized_identical():
    t = parse_opus(TILE.read_bytes())
    ab, sm, rf = (t.channels[k].copy() for k in ("AB", "ScSm", "ScRf"))
    ab[3, 10] = np.nan  # exercise every branch on copies of real spectra
    ab[4] += 3.0
    ab[5] -= 1.0
    sm[6, 0] = 0.0
    assert v1_flags(ab, sm, rf) == [_qc_flags(ab[i], sm[i], rf[i]) for i in range(len(ab))]


@need
@pytest.mark.parametrize("method", ["robust", "pca", "spatial"])
@pytest.mark.parametrize("shape_only", [False, True])
def test_dashboard_detector_bit_identical(method, shape_only):
    sys.path.insert(0, str(ROOT / "dashboard"))
    from data.spectral_adapter import SpectralSet
    from intelligence.anomaly import score

    t = parse_opus(TILE.read_bytes())
    r, c = np.divmod(np.arange(1024), 32)
    s = SpectralSet("t", t.wavenumbers, t.channels["AB"], pd.DataFrame({"pixel_row": r, "pixel_col": c, "tile": "t"}),
                    "VERIFIED_REAL", "absorbance")  # fmt: skip
    a = score(s, method, shape_only=shape_only)
    b = dashboard_score(t.channels["AB"], r, c, method, shape_only=shape_only)
    assert np.array_equal(a.scores, b["score"], equal_nan=True)
    assert np.array_equal(a.flagged, b["flagged"])


@need
def test_pixel_orientation_against_hdf5_cube(out):
    """Known-coordinate check: map[row, col] from pixel_row/pixel_col == cube[npy-1-row, col]."""
    h5py = pytest.importorskip("h5py")
    if not CUBE.exists():
        pytest.skip("cube sample missing")
    px, _ = out
    sm = np.array(px.column("sample_single_channel").to_pylist())
    rows, cols = np.array(px.column("pixel_row")), np.array(px.column("pixel_col"))
    cube_rows = np.array(px.column("cube_row"))
    with h5py.File(CUBE, "r") as f:
        cube = f["sample/0"][()]  # (882, 32, 32)
    for i in (0, 31, 32, 500, 1023):  # corners + interior
        assert np.array_equal(sm[i].astype("f8"), cube[:, cube_rows[i], cols[i]])
        assert cube_rows[i] == 31 - rows[i]
    assert (rows[:32] == 0).all() and (cols[:32] == np.arange(32)).all()  # row-major pixel_index


def test_known_coordinate_fixture_row_major():
    idx = np.arange(12)
    rows, cols = np.divmod(idx, 4)  # npx = 4, npy = 3
    assert rows.tolist() == [0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2]
    assert cols.tolist() == [0, 1, 2, 3] * 3
    assert (3 - 1 - rows).tolist()[:4] == [2, 2, 2, 2]  # cube_row flip


def test_nan_and_inf_preserved_bit_for_bit():
    a = np.array([[1.0, np.nan, -np.inf], [np.inf, 0.0, np.float32(1e-38)]], dtype=np.float32)
    arr = _list_f32(a)
    assert arr.type == pa.list_(pa.field("element", pa.float32(), nullable=False))
    back = np.array(arr.to_pylist(), dtype=np.float32)
    assert np.array_equal(back.view(np.uint32), a.view(np.uint32))
    assert arr.null_count == 0 and arr.values.null_count == 0


@pytest.mark.skipif(not TRUNCATED.exists(), reason="real truncated file not present")
def test_real_corrupt_file_quarantined():
    (b,) = process_tile(
        TRUNCATED.read_bytes(), "261009_x/r/FPA_trans/RN0706-11_Rep1_reg1_13.0", SilverV2Config()
    )
    row = b.to_pylist()[0]
    assert row["record_type"] == "quarantine" and row["quarantine_code"] == "NO_SPECTRAL_DATA"
    assert row["spectrum_id"] is None


@need
def test_common_stage_mode_keeps_v1_contract_only():
    from dataclasses import replace

    px, tile = process_tile(
        TILE.read_bytes(), PATH, replace(SilverV2Config(), quality_enabled=False)
    )
    assert px.column("absorbance").null_count == 0 and px.column("robust_score").null_count == 1024


def test_tile_keys_stable_and_content_independent():
    k = tile_keys(PATH)
    assert k["sample_id"] == "261008_RN0706-5_Rep1" and k["region"] == 11 and k["tile_number"] == 0
    assert k == tile_keys(PATH) and len(k["tile_id"]) == 20


def test_fast_medians_equal_numpy():
    rng = np.random.default_rng(0)
    x = rng.normal(size=(40, 6, 33))
    x[x > 1.3] = np.nan
    assert np.array_equal(
        nanmedian_lastaxis(x), np.nanmedian(x, axis=-1, keepdims=True), equal_nan=True
    )
    st = rng.normal(size=(8, 50, 20))
    cnt = rng.integers(3, 9, size=50)
    for i, c in enumerate(cnt):
        st[c:, i, :] = np.nan
    ref = np.stack([np.median(st[: cnt[i], i, :], axis=0) for i in range(50)])
    assert np.array_equal(masked_median(st, cnt), ref)
