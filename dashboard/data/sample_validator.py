"""Validate and parse a locally supplied sample file (bytes in memory; nothing leaves the machine).

Supported (and why):
  .0              Bruker OPUS FPA tile, parsed with the project's validated reader (ftir_platform.opus)
  .csv / .txt     numeric table: first column = wavenumber (cm^-1), other columns = spectra,
                  OR first row = wavenumbers with one spectrum per row (auto-detected)
  .parquet        same two layouts as CSV
NOT supported:    .hdf5 / .h5 (no validated absorbance reader: cubes lack per-tile references),
                  .npz (provenance of existing exports unverified), anything else.
Measurement type is read from the file where possible, otherwise "unknown" unless the user declares it.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import PurePath

import numpy as np
import pandas as pd

from .spectral_adapter import SpectralSet

MAX_BYTES = 250 * 1024 * 1024
SUPPORTED = (".0", ".csv", ".txt", ".parquet")
UNSUPPORTED_REASONS = {
    ".hdf5": "HDF5 cubes have no validated absorbance reader (they store only one reference scan per region).",
    ".h5": "HDF5 cubes have no validated absorbance reader (they store only one reference scan per region).",
    ".npz": "NPZ exports have unverified provenance (negative single-channel values observed).",
}


class SampleError(ValueError):
    pass


@dataclass
class ValidationReport:
    filename: str
    file_type: str
    n_spectra: int = 0
    n_points: int = 0
    axis_min: float | None = None
    axis_max: float | None = None
    axis_order: str | None = None
    value_kind: str = "unknown"
    value_kind_source: str = "not stated in file"
    nonfinite_values: int = 0
    spectra_with_nonfinite: int = 0
    constant_spectra: int = 0
    has_coordinates: bool = False
    warnings: list[str] = field(default_factory=list)


def _ext(name: str) -> str:
    return PurePath(name).suffix.lower()


def _guess_kind(header_text: str) -> tuple[str, str]:
    h = header_text.lower()
    if "absorb" in h or h.strip() in ("ab", "a"):
        return "absorbance", "column header"
    if "transm" in h or "%t" in h:
        return "transmittance", "column header"
    return "unknown", "not stated in file"


def _validate_axis(axis: np.ndarray, rep: ValidationReport) -> None:
    if axis.size < 10:
        raise SampleError(f"spectral axis has only {axis.size} points (need >= 10)")
    if not np.isfinite(axis).all():
        raise SampleError("spectral axis contains non-numeric or missing values")
    if np.unique(axis).size != axis.size:
        raise SampleError("spectral axis contains duplicate wavenumbers")
    d = np.diff(axis)
    if not (np.all(d > 0) or np.all(d < 0)):
        raise SampleError("spectral axis is not monotonic")
    if axis.min() < 100 or axis.max() > 15000:
        rep.warnings.append(
            f"axis range {axis.min():.0f}-{axis.max():.0f} is unusual for cm^-1; check units"
        )
    rep.axis_min, rep.axis_max = float(axis.min()), float(axis.max())
    rep.axis_order = "descending" if axis[0] > axis[-1] else "ascending"


def _table_to_set(df: pd.DataFrame, name: str, rep: ValidationReport) -> SpectralSet:
    if df.empty or df.shape[1] < 2:
        raise SampleError(
            "file has no spectra (need a wavenumber column plus >= 1 spectrum column)"
        )
    header = [str(c) for c in df.columns]
    hdr_nums = pd.to_numeric(pd.Series(header[1:]), errors="coerce")
    if hdr_nums.notna().all() and len(header) > 10:  # row layout: header = wavenumbers
        axis = hdr_nums.to_numpy(float)
        ids = df.iloc[:, 0].astype(str).tolist()
        Y = df.iloc[:, 1:].apply(pd.to_numeric, errors="coerce").to_numpy(float)
        kind, src = _guess_kind(header[0])
    else:  # column layout: first column = wavenumber
        axis = pd.to_numeric(df.iloc[:, 0], errors="coerce").to_numpy(float)
        ids = header[1:]
        Y = df.iloc[:, 1:].apply(pd.to_numeric, errors="coerce").to_numpy(float).T
        kind, src = _guess_kind(" ".join(header[1:]))
    _validate_axis(axis, rep)
    if Y.size == 0 or Y.shape[0] == 0:
        raise SampleError("file has no spectra")
    rep.value_kind, rep.value_kind_source = kind, src
    meta = pd.DataFrame({"spectrum_id": ids, "sample": name, "tile": name})
    return SpectralSet(name, axis, Y, meta, "REAL_PENDING_QC", kind, "raw instrument measurement",
                       f"local upload: {name}")  # fmt: skip


def _opus_to_set(data: bytes, name: str, rep: ValidationReport) -> SpectralSet:
    from ftir_platform.opus import OpusFormatError, parse_opus

    try:
        t = parse_opus(data)
    except OpusFormatError as e:
        raise SampleError(f"OPUS file rejected by the validated reader: {e.code} ({e})") from e
    if "AB" not in t.channels:
        raise SampleError("OPUS file has no absorbance (AB) block")
    axis = t.wavenumbers
    _validate_axis(axis, rep)
    rep.value_kind, rep.value_kind_source = (
        "absorbance",
        "OPUS AB block (validated: AB = log10(ScRf/ScSm))",
    )
    n = t.npx * t.npy
    tile = PurePath(name).stem
    meta = pd.DataFrame({"spectrum_id": [t.spectrum_id(i) for i in range(n)], "sample": tile, "tile": tile,
                         "pixel_index": np.arange(n), "pixel_row": np.arange(n) // t.npx,
                         "pixel_col": np.arange(n) % t.npx, "source_sha256": t.source_sha256})  # fmt: skip
    rep.has_coordinates = True
    s = SpectralSet(tile, axis, t.channels["AB"], meta, "REAL_PENDING_QC", "absorbance",
                    "raw instrument measurement", f"local upload: {name} (OPUS, sha256 {t.source_sha256[:12]}...)")  # fmt: skip
    s.notes.append(
        f"Instrument: {t.params.get('instrument', {}).get('INS')}; sample name in file: {t.params.get('sample', {}).get('SNM')}"
    )
    return s


def validate_sample(
    data: bytes, filename: str, declared_kind: str | None = None
) -> tuple[SpectralSet, ValidationReport]:
    """Parse + validate an uploaded file. Raises SampleError with a user-readable reason."""
    ext = _ext(filename)
    rep = ValidationReport(filename=filename, file_type=ext or "(none)")
    if ext in UNSUPPORTED_REASONS:
        raise SampleError(f"{ext} files are not supported: {UNSUPPORTED_REASONS[ext]}")
    if ext not in SUPPORTED:
        raise SampleError(f"unsupported file type '{ext}'. Supported: {', '.join(SUPPORTED)}")
    if len(data) == 0:
        raise SampleError("file is empty")
    if len(data) > MAX_BYTES:
        raise SampleError(
            f"file is {len(data) / 1e6:.0f} MB; the local limit is {MAX_BYTES / 1e6:.0f} MB"
        )
    name = PurePath(filename).stem
    if ext == ".0":
        s = _opus_to_set(data, name, rep)
    elif ext == ".parquet":
        try:
            df = pd.read_parquet(io.BytesIO(data))
        except Exception as e:  # noqa: BLE001
            raise SampleError(f"not a readable Parquet file: {type(e).__name__}") from e
        s = _table_to_set(df, name, rep)
    else:
        text = data.decode("utf-8", errors="replace")
        sep = "\t" if text.count("\t") > text.count(",") else ("," if "," in text else r"\s+")
        try:
            df = pd.read_csv(io.StringIO(text), sep=sep, engine="python", comment="#")
        except Exception as e:  # noqa: BLE001
            raise SampleError(f"could not parse as a delimited table: {type(e).__name__}") from e
        s = _table_to_set(df, name, rep)
    if declared_kind and declared_kind != "unknown" and rep.value_kind == "unknown":
        s = SpectralSet(s.name, s.axis.copy(), np.array(s.spectra), s.meta, s.provenance, declared_kind,
                        s.processing, s.source_description, s.notes)  # fmt: skip
        rep.value_kind, rep.value_kind_source = declared_kind, "declared by user at upload"
    Y = np.asarray(s.spectra, dtype=np.float64)
    fin = np.isfinite(Y)
    rep.n_spectra, rep.n_points = s.n, int(s.axis.size)
    rep.nonfinite_values = int((~fin).sum())
    rep.spectra_with_nonfinite = int((~fin).any(axis=1).sum())
    with np.errstate(all="ignore"):
        ptp = np.nanmax(Y, axis=1) - np.nanmin(Y, axis=1)
    rep.constant_spectra = int((np.nan_to_num(ptp, nan=0.0) < 1e-9).sum())
    rep.has_coordinates = rep.has_coordinates or s.has_coordinates()
    if rep.spectra_with_nonfinite:
        rep.warnings.append(
            f"{rep.spectra_with_nonfinite} spectra contain missing/non-finite values (kept, flagged)"
        )
    if rep.constant_spectra:
        rep.warnings.append(f"{rep.constant_spectra} spectra are constant (flat)")
    if rep.value_kind == "unknown":
        rep.warnings.append(
            "measurement type (absorbance/transmittance) not stated; axis labelled as unknown intensity"
        )
    return s, rep
