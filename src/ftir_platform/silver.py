"""Bronze OPUS tile -> Silver records (pure functions; no Spark, no I/O).

One call per source file returns a list of dict records sharing one unified schema, where
`record_type` is one of:
  "tile"       - 1 per parsed file: acquisition metadata + lineage
  "spectrum"   - 1 per pixel: raw float32 channels as recorded + QC flags (flags never alter values)
  "quarantine" - 1 per file that cannot be parsed/validated, with a stable reason code
"""

from __future__ import annotations

import hashlib
import json

import numpy as np

from .opus import PARSER_VERSION, OpusFormatError, parse_opus

# QC thresholds: FLAGS ONLY (values are never modified or dropped)
AB_HIGH = 2.5  # likely detector saturation / opaque particle
AB_LOW = -0.1  # strong negative absorbance: reference/background mismatch

UNIFIED_FIELDS = [
    "record_type", "bronze_path", "source_sha256", "file_length", "parser_version",
    # tile
    "sample_name", "acquired_date", "acquired_time", "instrument", "detector", "resolution_cm1",
    "n_scans", "pixel_pitch_x_um", "pixel_pitch_y_um", "npx", "npy", "n_points",
    "first_wavenumber_cm1", "last_wavenumber_cm1", "params_json", "unparsed_blocks_json",
    # spectrum
    "spectrum_id", "pixel_index", "pixel_row", "pixel_col", "cube_row",
    "absorbance", "sample_single_channel", "reference_single_channel", "qc_flags",
    # quarantine
    "quarantine_code", "quarantine_detail",
]  # fmt: skip


def _base(path: str, sha: str, n: int) -> dict:
    rec = dict.fromkeys(UNIFIED_FIELDS)
    rec.update(bronze_path=path, source_sha256=sha, file_length=n, parser_version=PARSER_VERSION)
    return rec


def _qc_flags(ab: np.ndarray, sm: np.ndarray, rf: np.ndarray) -> list[str]:
    flags = []
    if not (np.isfinite(ab).all() and np.isfinite(sm).all() and np.isfinite(rf).all()):
        flags.append("NONFINITE_VALUES")
    if np.nanmax(ab) > AB_HIGH:
        flags.append("AB_ABOVE_2_5")
    if np.nanmin(ab) < AB_LOW:
        flags.append("AB_BELOW_NEG_0_1")
    if (sm <= 0).any() or (rf <= 0).any():
        flags.append("NONPOSITIVE_SINGLE_CHANNEL")
    return flags


def tile_to_records(content: bytes, bronze_path: str) -> list[dict]:
    sha = hashlib.sha256(content).hexdigest()
    try:
        t = parse_opus(content)
        missing = {"AB", "ScSm", "ScRf"} - t.channels.keys()
        if missing:
            raise OpusFormatError("MISSING_CHANNELS", ",".join(sorted(missing)))
    except OpusFormatError as e:
        q = _base(bronze_path, sha, len(content))
        q.update(record_type="quarantine", quarantine_code=e.code, quarantine_detail=str(e))
        return [q]

    p = t.params
    tile = _base(bronze_path, sha, len(content))
    tile.update(
        record_type="tile",
        sample_name=p.get("sample", {}).get("SNM"),
        acquired_date=p["data_ScSm"].get("DAT"),
        acquired_time=p["data_ScSm"].get("TIM"),
        instrument=p.get("instrument", {}).get("INS"),
        detector=p.get("optics", {}).get("DTC"),
        resolution_cm1=p.get("acquisition", {}).get("RES"),
        n_scans=p.get("acquisition", {}).get("NSS"),
        pixel_pitch_x_um=p["data_ScSm"].get("DDX"),
        pixel_pitch_y_um=p["data_ScSm"].get("DDY"),
        npx=t.npx,
        npy=t.npy,
        n_points=t.n_points,
        first_wavenumber_cm1=float(t.first_wavenumber),
        last_wavenumber_cm1=float(t.last_wavenumber),
        params_json=json.dumps(p, sort_keys=True, default=str),
        unparsed_blocks_json=json.dumps(t.unparsed_blocks),
    )
    out = [tile]
    ab, sm, rf = t.channels["AB"], t.channels["ScSm"], t.channels["ScRf"]
    for i in range(t.npx * t.npy):
        r = _base(bronze_path, sha, len(content))
        row, col = divmod(i, t.npx)
        r.update(
            record_type="spectrum",
            spectrum_id=t.spectrum_id(i),
            pixel_index=i,
            pixel_row=row,
            pixel_col=col,
            cube_row=t.npy - 1 - row,  # row index in the derived *_FPA_trans.hdf5 cube
            n_points=t.n_points,
            first_wavenumber_cm1=float(t.first_wavenumber),
            last_wavenumber_cm1=float(t.last_wavenumber),
            absorbance=ab[i].tolist(),
            sample_single_channel=sm[i].tolist(),
            reference_single_channel=rf[i].tolist(),
            qc_flags=_qc_flags(ab[i], sm[i], rf[i]),
        )
        out.append(r)
    return out
