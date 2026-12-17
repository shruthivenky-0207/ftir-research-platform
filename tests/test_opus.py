"""OPUS parser tests against REAL Riverbed sample files (no synthetic spectra).

Samples are lab data and are git-ignored. Place them under data/samples/ (see README), or the
tests are skipped.
"""

import json
from pathlib import Path

import numpy as np
import pytest

from ftir_platform.opus import OpusFormatError, parse_opus

SAMPLES = Path(__file__).resolve().parents[1] / "data" / "samples"
TILE = SAMPLES / "RN0706-5_Rep1_reg11_0.0"
TRUNCATED = SAMPLES / "RN0706-11_Rep1_reg1_13.0"
CUBE = SAMPLES / "RN0706-5_Rep1_reg11_FPA_trans.hdf5"

need = pytest.mark.skipif(not TILE.exists(), reason="real sample files not present")


@need
def test_tile_structure_and_metadata():
    t = parse_opus(TILE.read_bytes())
    assert (t.npx, t.npy, t.n_points) == (32, 32, 882)
    assert set(t.channels) == {"ScSm", "ScRf", "AB"}
    for a in t.channels.values():
        assert a.shape == (1024, 882) and a.dtype == np.float32 and np.isfinite(a).all()
    assert t.wavenumbers[0] == pytest.approx(3996.3595174737193)
    assert t.wavenumbers[-1] == pytest.approx(1199.860125182737)
    assert t.params["sample"]["SNM"] == "RN0706-5_Rep1_reg11_0"
    assert t.params["acquisition"]["RES"] == 8.0


@need
def test_ab_identity_holds():
    t = parse_opus(TILE.read_bytes())
    calc = np.log10(t.channels["ScRf"].astype("f8") / t.channels["ScSm"].astype("f8"))
    assert np.max(np.abs(calc - t.channels["AB"])) < 1e-6


@need
def test_matches_derived_hdf5_cube_exactly():
    h5py = pytest.importorskip("h5py")
    if not CUBE.exists():
        pytest.skip("cube sample missing")
    t = parse_opus(TILE.read_bytes())
    with h5py.File(CUBE, "r") as f:
        cube = np.moveaxis(f["sample/0"][()], 0, -1)  # (32,32,882)
        wn = f["wavenumbers"][()]
        assert json.loads(f["sample/0"].attrs["metadata"])["TIM"] == t.params["data_ScSm"]["TIM"]
    tile = t.channels["ScSm"].reshape(32, 32, 882)[::-1]  # cube rows are vertically flipped
    assert np.array_equal(tile.astype("f8"), cube)
    assert np.array_equal(t.wavenumbers, wn)


@need
def test_deterministic_ids():
    b = TILE.read_bytes()
    a, c = parse_opus(b), parse_opus(b)
    assert a.source_sha256 == c.source_sha256
    assert a.spectrum_id(0) == c.spectrum_id(0) != a.spectrum_id(1)


@pytest.mark.skipif(not TRUNCATED.exists(), reason="real truncated sample not present")
def test_truncated_real_file_is_quarantined():
    with pytest.raises(OpusFormatError) as e:
        parse_opus(TRUNCATED.read_bytes())
    assert e.value.code == "NO_SPECTRAL_DATA"


def test_rejects_non_opus_bytes():
    with pytest.raises(OpusFormatError) as e:
        parse_opus(b"not an opus file at all, definitely not")
    assert e.value.code == "BAD_MAGIC"
