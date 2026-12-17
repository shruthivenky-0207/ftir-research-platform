"""Fixtures: REAL Silver spectra (pilot extract of spectra@v5 if present, else the parsed real tile,
which is byte-identical to Silver per Phase 3 validation). Tests that need perturbed inputs
(NaN, constant, drift) derive them from COPIES of real spectra and say so explicitly."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
PILOT = ROOT / "data/gold/pilot_silver.parquet"
TILE = ROOT / "data/samples/RN0706-5_Rep1_reg11_0.0"
AXIS = np.linspace(3996.3595174737193, 1199.860125182737, 882)


@pytest.fixture(scope="session")
def axis():
    return AXIS.copy()


@pytest.fixture(scope="session")
def real_rows():
    if PILOT.exists():
        df = pd.read_parquet(PILOT)
        return df
    if TILE.exists():
        from ftir_platform.opus import parse_opus

        t = parse_opus(TILE.read_bytes())
        return pd.DataFrame({
            "spectrum_id": [t.spectrum_id(i) for i in range(1024)],
            "source_sha256": t.source_sha256,
            "bronze_path": "261008_RN0706-5_Rep1/RN0706-5_Rep1_reg11/FPA_trans/RN0706-5_Rep1_reg11_0.0",
            "pixel_index": range(1024), "pixel_row": [i // 32 for i in range(1024)],
            "pixel_col": [i % 32 for i in range(1024)], "first_wavenumber_cm1": 3996.3595174737193,
            "last_wavenumber_cm1": 1199.860125182737, "qc_flags": [[] for _ in range(1024)],
            "absorbance": list(t.channels["AB"]),
        })  # fmt: skip
    pytest.skip("no real Silver spectra available locally")


@pytest.fixture(scope="session")
def real_ab(real_rows):
    return np.stack(real_rows.absorbance.to_numpy()).astype(np.float32)


@pytest.fixture(scope="session")
def clean_spectrum(real_ab, axis):
    """A real spectrum that passes Gold QC with default settings."""
    from ftir_platform.gold.configuration import QCConfig
    from ftir_platform.gold.spectral_qc import classify, spectrum_metrics

    st, _ = classify(spectrum_metrics(real_ab, axis), QCConfig())
    idx = np.where(st == "ELIGIBLE")[0]
    if len(idx) == 0:
        pytest.skip("no ELIGIBLE real spectrum in fixture")
    return real_ab[idx[0]].copy()
