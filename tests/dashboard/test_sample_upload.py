"""[3][5][6][7][8][14] Upload validation on real and controlled inputs (all in memory)."""

import io
import json

import numpy as np
import pandas as pd
import pytest
from conftest import DEMO, REAL_OPUS, TRUNCATED_OPUS
from data.sample_validator import SampleError, validate_sample
from views.sample_upload import summary_document


def csv_bytes(df: pd.DataFrame, header_comment: str = "") -> bytes:
    b = io.StringIO()
    if header_comment:
        b.write(header_comment + "\n")
    df.to_csv(b, index=False)
    return b.getvalue().encode()


AX = np.linspace(4000, 1200, 300)


@pytest.mark.skipif(not REAL_OPUS.exists(), reason="real OPUS sample absent")
def test_real_opus_upload_parsed_with_coordinates():
    s, rep = validate_sample(REAL_OPUS.read_bytes(), REAL_OPUS.name)
    assert s.spectra.shape == (1024, 882) and rep.value_kind == "absorbance" and rep.has_coordinates
    assert s.provenance == "REAL_PENDING_QC"  # uploads are never auto-"verified"


@pytest.mark.parametrize("name,data,msg", [
    ("x.hdf5", b"\x89HDF", "not supported"), ("x.npz", b"PK", "not supported"), ("x.docx", b"abc", "unsupported"),
    ("x.csv", b"", "empty"), ("x.csv", b"hello\nworld\n", "spectra"),
])  # fmt: skip
def test_03_invalid_files_rejected(name, data, msg):
    with pytest.raises(SampleError, match=msg):
        validate_sample(data, name)


@pytest.mark.skipif(not TRUNCATED_OPUS.exists(), reason="real truncated sample absent")
def test_03b_truncated_real_opus_rejected():
    with pytest.raises(SampleError, match="NO_SPECTRAL_DATA"):
        validate_sample(TRUNCATED_OPUS.read_bytes(), "truncated.0")


def test_05_absorbance_transmittance_labelling():
    y = np.exp(-(((AX - 2900) / 30) ** 2))
    s, rep = validate_sample(
        csv_bytes(pd.DataFrame({"wavenumber": AX, "absorbance_1": y})), "a.csv"
    )
    assert rep.value_kind == "absorbance" and "Absorbance" in s.y_label
    s, rep = validate_sample(
        csv_bytes(pd.DataFrame({"wavenumber": AX, "%T sample": 100 - y})), "t.csv"
    )
    assert rep.value_kind == "transmittance"
    s, rep = validate_sample(csv_bytes(pd.DataFrame({"wavenumber": AX, "s1": y})), "u.csv")
    assert rep.value_kind == "unknown" and "unknown" in s.y_label
    s, rep = validate_sample(
        csv_bytes(pd.DataFrame({"wavenumber": AX, "s1": y})), "u.csv", declared_kind="absorbance"
    )
    assert rep.value_kind == "absorbance" and rep.value_kind_source == "declared by user at upload"


def test_06_missing_values_flagged_not_dropped():
    y = np.sin(AX / 100)
    y[[3, 7]] = np.nan
    s, rep = validate_sample(
        csv_bytes(pd.DataFrame({"wavenumber": AX, "s1": y, "s2": np.cos(AX / 90)})), "m.csv"
    )
    assert s.n == 2 and rep.nonfinite_values == 2 and rep.spectra_with_nonfinite == 1


def test_07_empty_sample_rejected():
    with pytest.raises(SampleError):
        validate_sample(csv_bytes(pd.DataFrame({"wavenumber": AX})), "e.csv")


def test_08_constant_spectrum_reported():
    _, rep = validate_sample(
        csv_bytes(pd.DataFrame({"wavenumber": AX, "flat": np.full(AX.size, 0.4)})), "c.csv"
    )
    assert rep.constant_spectra == 1


def test_axis_problems_rejected():
    bad = AX.copy()
    bad[10] = bad[9]
    with pytest.raises(SampleError, match="duplicate"):
        validate_sample(csv_bytes(pd.DataFrame({"wavenumber": bad, "s": AX})), "d.csv")
    nonmono = AX.copy()
    nonmono[[50, 60]] = nonmono[
        [60, 50]
    ]  # swap two points: same length, not monotonic, no duplicates
    with pytest.raises(SampleError, match="monotonic"):
        validate_sample(
            csv_bytes(pd.DataFrame({"wavenumber": nonmono, "s": np.ones(AX.size)})), "n.csv"
        )


def test_row_layout_supported():
    df = pd.DataFrame([[f"px{i}", *np.random.default_rng(i).random(AX.size)] for i in range(3)],
                      columns=["absorbance id", *[f"{w:.3f}" for w in AX]])  # fmt: skip
    s, rep = validate_sample(csv_bytes(df), "rows.csv")
    assert s.n == 3 and rep.n_points == AX.size


def test_demo_files_load():
    s, rep = validate_sample(
        (DEMO / "SYNTHETIC_FIXTURE_not_lab_data.csv").read_bytes(),
        "SYNTHETIC_FIXTURE_not_lab_data.csv",
    )
    assert rep.value_kind == "transmittance" and s.n == 3
    real = DEMO / "real_silver_5_spectra_absorbance.csv"
    if real.exists():
        s, rep = validate_sample(real.read_bytes(), real.name)
        assert s.n == 5 and rep.value_kind == "absorbance" and rep.n_points == 882


def test_14_local_export_summary():
    y = np.exp(-(((AX - 2900) / 30) ** 2))
    s, rep = validate_sample(
        csv_bytes(pd.DataFrame({"wavenumber": AX, "absorbance_1": y})), "a.csv"
    )
    doc = summary_document(s, rep, "0" * 64)
    blob = json.dumps(doc)
    assert doc["n_spectra"] == 1 and doc["measurement_type"] == "absorbance"
    assert "Not laboratory-approved" in doc["disclaimer"] and "polymer" in doc["disclaimer"]
    assert "probability" not in blob.lower()


def test_size_limit(monkeypatch):
    import data.sample_validator as sv

    monkeypatch.setattr(sv, "MAX_BYTES", 10)
    with pytest.raises(SampleError, match="limit"):
        sv.validate_sample(b"0123456789abc", "big.csv")
