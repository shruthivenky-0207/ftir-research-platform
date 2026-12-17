"""[15][17] Idempotent Gold writes with lineage, on a REAL Silver extract (local Delta, tmp dir)."""

import importlib.util
from pathlib import Path

import pytest
from deltalake import DeltaTable

from ftir_platform.gold.configuration import VARIANTS
from ftir_platform.gold.store import GoldStore

ROOT = Path(__file__).resolve().parents[2]
PILOT = ROOT / "data/gold/pilot_silver.parquet"
TILES = ROOT / "data/gold/silver_tiles_v4.parquet"
pytestmark = pytest.mark.skipif(not (PILOT.exists() and TILES.exists()), reason="pilot not built")


def runner():
    spec = importlib.util.spec_from_file_location("gr", ROOT / "scripts/gold_run_preprocessing.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def small_input(tmp_path_factory):
    import pandas as pd

    p = tmp_path_factory.mktemp("in") / "small.parquet"
    df = pd.read_parquet(PILOT)
    df.groupby("stratum", group_keys=False).head(150).to_parquet(p)  # every stratum represented
    return p


def counts(store):
    out = {}
    for t, k in [("gold_spectrum_qc", ["spectrum_id", "qc_version"]),
                 ("gold_preprocessed_spectra", ["spectrum_id", "config_id"]),
                 ("gold_processing_exceptions", ["spectrum_id", "config_id", "stage"])]:  # fmt: skip
        df = DeltaTable(f"{store}/{t}").to_pandas(columns=k)
        out[t] = (len(df), int(df.duplicated().sum()))
    return out


def test_15_identical_rerun_no_duplicates(small_input, tmp_path):
    g = runner()
    store = GoldStore(tmp_path / "gold")
    r1 = g.run(str(small_input), VARIANTS["C_asls_l2"], store, chunk=256)
    c1 = counts(tmp_path / "gold")
    r2 = g.run(str(small_input), VARIANTS["C_asls_l2"], store, chunk=256)
    assert r1["status"] == r2["status"] == "COMMITTED"
    assert r2["n_new_rows"] == 0 and counts(tmp_path / "gold") == c1
    assert all(d == 0 for _, d in c1.values())


def test_17_lineage_preserved(small_input, tmp_path):
    g = runner()
    g.run(str(small_input), VARIANTS["C_asls_l2"], GoldStore(tmp_path / "g"), chunk=256)
    qc = DeltaTable(f"{tmp_path}/g/gold_spectrum_qc").to_pandas()
    assert qc[["drive_file_id", "s3_version_id", "bronze_uri", "source_sha256"]].notna().all().all()
    assert qc.bronze_uri.str.startswith("s3://qsd-ftir-bronze/raw/ftir_samples/").all()
    assert (qc.silver_spectra_version == 5).all() and (qc.silver_tiles_version == 4).all()


def test_new_config_is_new_version_not_overwrite(small_input, tmp_path):
    g = runner()
    store = GoldStore(tmp_path / "v")
    g.run(str(small_input), VARIANTS["C_asls_l2"], store, chunk=256)
    before = DeltaTable(f"{tmp_path}/v/gold_preprocessed_spectra").to_pandas()
    g.run(str(small_input), VARIANTS["B_rubberband"], store, chunk=256)
    after = DeltaTable(f"{tmp_path}/v/gold_preprocessed_spectra").to_pandas()
    old = after[after.config_id == VARIANTS["C_asls_l2"].config_id]
    assert len(old) == len(before)  # historical version preserved
    assert after.config_id.nunique() == 2


def test_schema_enforced(tmp_path):
    import pyarrow as pa

    store = GoldStore(tmp_path / "s")
    with pytest.raises((KeyError, ValueError, pa.ArrowInvalid)):
        store.merge_insert("gold_spectrum_qc", pa.table({"unexpected_column": [1]}))
