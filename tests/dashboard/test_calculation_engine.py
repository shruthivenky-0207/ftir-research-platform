"""Calculation engine: full-population QC reproduces published counts; tile QC agrees across code paths."""

import numpy as np
import pytest
from data import local_loader as L
from intelligence import calculation_engine as E

from ftir_platform.gold.configuration import QCConfig

pytestmark = pytest.mark.skipif(
    not L.available_sources()["qc_population"], reason="local Phase 4 metrics not present"
)
TILE = "eb4f09c680ad5f1718a7ab97b88a1e46e75b10cdc2abb938e718f7d59a611c93"  # RN0706-5_Rep1_reg4_7 (real, local slice)


def test_population_tile_qc_reproduces_published_full_silver_counts():
    t = E.population_tile_qc(QCConfig())
    assert len(t) == 2985 and t.n_spectra.sum() == 3_056_640
    assert {
        k: int(t[k].sum()) for k in ("ELIGIBLE", "WARNING", "EXCLUDED", "INVALID")
    } == E.full_silver_counts()


def test_tile_qc_from_spectra_matches_population_metrics_for_same_tile():
    status, _, _ = E.tile_qc(TILE, QCConfig())
    row = E.population_tile_qc(QCConfig()).set_index("source_sha256").loc[TILE]
    assert E.status_counts(status) == {
        k: int(row[k]) for k in ("ELIGIBLE", "WARNING", "EXCLUDED", "INVALID")
    }


def test_slice_counts_cover_exactly_36_tiles():
    assert sum(E.slice_counts().values()) == 36 * 1024


def test_diagnose_reports_measured_value_and_threshold():
    cfg = QCConfig()
    status, flags, m = E.tile_qc(TILE, cfg)
    i = next(i for i, f in enumerate(flags) if "HIGH_AB_BANDS" in f)
    d = E.diagnose(m, i, status, flags, cfg)
    chk = next(c for c in d["checks"] if c["rule"] == "HIGH_AB_BANDS")
    assert chk["triggered"] and chk["measured"] > 2.5 and "2.5" in chk["test"]


def test_derived_cache_is_versioned_by_qc_config_and_outside_data_layers():
    h1, h2 = E.qc_hash(QCConfig()), E.qc_hash(QCConfig(high_ab_threshold=2.0))
    assert h1 != h2
    assert "derived" in str(E.DERIVED) and "gold" not in str(E.DERIVED).split("data/")[-1]


def test_tile_set_is_read_only():
    s = E.tile_set(TILE)
    with pytest.raises(ValueError):
        s.spectra[0, 0] = np.float32(0)
