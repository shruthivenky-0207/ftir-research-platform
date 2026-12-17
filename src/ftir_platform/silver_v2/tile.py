"""One Bronze OPUS object -> Arrow record batches for every Silver v2 table (pure; no Spark, no I/O).

Grain: one call per source object (tile), bounded memory (~0.3 GB peak for a 32x32x882 tile).
Output: a list of pyarrow.RecordBatch sharing UNIFIED_SCHEMA, discriminated by `record_type`:
  'pixel'       1 per FPA pixel: decoded channels (as recorded) + v1 flags + metrics + scores + reason
                codes + baseline/experimental decisions + subtraction status / corrected spectrum
  'tile'        1 per parsed object: acquisition metadata, lineage, tile summary (JSON), timings
  'quarantine'  1 per object that cannot be parsed, with a stable reason code
Spectral arrays are built zero-copy from numpy (pa.ListArray over a flat float32 buffer), so NaN/inf
are preserved bit-for-bit (the v1 pandas->Arrow NaN->null failure mode cannot occur).
"""

from __future__ import annotations

import hashlib
import json
import re
import time

import numpy as np
import pyarrow as pa

from ..gold.spectral_qc import classify, spectrum_metrics
from ..opus import PARSER_VERSION, OpusFormatError, parse_opus
from . import SILVER_V2_VERSION
from .baseline import dashboard_score, robust_scale, spatial_reference, v1_flags
from .config import SilverV2Config
from .quality import tile_quality
from .subtraction import subtract_tile

F32 = pa.float32()
F64 = pa.float64()
I32 = pa.int32()
STR = pa.string()
BOOL = pa.bool_()
F32_LIST = pa.list_(pa.field("element", F32, nullable=False))
STR_LIST = pa.list_(STR)

GOLD_METRICS = ("ab_max", "ab_min", "ab_argmax_cm1", "frac_above_high", "noise_quiet", "signal", "snr",
                "co2_excess", "h2o_roughness", "baseline_drift", "noise_saturated", "ptp")  # fmt: skip
BASELINE_METHODS = ("robust", "pca", "spatial")
ENHANCED_METRICS = ("ab_ptp", "sm_ptp_rel", "saturation_frac", "baseline_offset_ab", "baseline_offset_z",
                    "quiet_level_ab", "population_distance", "population_z", "neighbour_distance",
                    "neighbour_z", "broadband_share", "band_structure", "spike_z", "spike_cm1", "artifact_score")  # fmt: skip
ENHANCED_INTS = ("n_neighbours", "n_coherent_neighbours", "spike_width", "n_artifact_neighbours")

FIELDS: list[tuple[str, pa.DataType]] = [
    ("record_type", STR), ("bronze_path", STR), ("tile_id", STR), ("sample_id", STR), ("region", I32),
    ("tile_number", I32), ("source_sha256", STR), ("file_length", pa.int64()),
    ("source_mtime_ms", pa.int64()), ("parser_version", STR), ("silver_v2_version", STR),
    ("config_id", STR),
    # tile
    ("sample_name", STR), ("acquired_date", STR), ("acquired_time", STR), ("instrument", STR),
    ("detector", STR), ("resolution_cm1", F64), ("n_scans", I32), ("pixel_pitch_x_um", F64),
    ("pixel_pitch_y_um", F64), ("npx", I32), ("npy", I32), ("n_points", I32),
    ("first_wavenumber_cm1", F64), ("last_wavenumber_cm1", F64), ("params_json", STR),
    ("unparsed_blocks_json", STR), ("tile_summary_json", STR), ("decode_ms", F64), ("qc_ms", F64),
    ("arrow_ms", F64),
    # quarantine
    ("quarantine_code", STR), ("quarantine_detail", STR),
    # pixel: decoded
    ("spectrum_id", STR), ("pixel_index", I32), ("pixel_row", I32), ("pixel_col", I32), ("cube_row", I32),
    ("absorbance", F32_LIST), ("sample_single_channel", F32_LIST), ("reference_single_channel", F32_LIST),
    ("qc_flags", STR_LIST),
    # pixel: gold QC metrics + status (existing rules)
    ("n_nonfinite", I32), *[(m, F64) for m in GOLD_METRICS], ("gold_status", STR), ("gold_flags", STR_LIST),
    # pixel: baseline dashboard detector (scores + flags at the dashboard operating point)
    *[(f"{m}_{k}", t) for m in BASELINE_METHODS for k, t in (("score", F64), ("z", F64), ("flag", BOOL))],
    # pixel: enhanced (experimental)
    *[(m, F64) for m in ENHANCED_METRICS], *[(m, I32) for m in ENHANCED_INTS],
    ("reason_codes", STR_LIST), ("artifact_candidate", BOOL),
    # pixel: subtraction
    ("subtraction_status", STR), ("subtraction_reference_id", STR), ("subtraction_method", STR),
    ("corrected_absorbance", F32_LIST), ("subtraction_change_rms", F64),
]  # fmt: skip
UNIFIED_SCHEMA = pa.schema([pa.field(n, t) for n, t in FIELDS])
NAMES = [n for n, _ in FIELDS]

_TILE_RE = re.compile(r"_reg(\d+)_(\d+)\.\d+$")


def tile_keys(bronze_path: str) -> dict:
    """Stable, content-independent keys from the Bronze path (tile_id survives a content change)."""
    m = _TILE_RE.search(bronze_path)
    return {
        "bronze_path": bronze_path,
        "tile_id": hashlib.sha256(bronze_path.encode()).hexdigest()[:20],
        "sample_id": bronze_path.split("/", 1)[0],
        "region": int(m.group(1)) if m else None,
        "tile_number": int(m.group(2)) if m else None,
    }


def _list_f32(a2d: np.ndarray) -> pa.ListArray:
    a2d = np.ascontiguousarray(a2d, dtype=np.float32)
    n, p = a2d.shape
    offsets = pa.array(np.arange(0, n * p + 1, p, dtype=np.int32))
    return pa.ListArray.from_arrays(offsets, pa.array(a2d.reshape(-1), type=F32)).cast(F32_LIST)


def _batch(n: int, cols: dict) -> pa.RecordBatch:
    arrays = []
    for name, typ in FIELDS:
        v = cols.get(name)
        if v is None:
            arrays.append(pa.nulls(n, typ))
        elif isinstance(v, pa.Array):
            arrays.append(v)
        elif isinstance(v, np.ndarray):
            arrays.append(pa.array(v, type=typ, from_pandas=False))
        elif isinstance(v, list):
            arrays.append(pa.array(v, type=typ))
        else:  # scalar broadcast
            arrays.append(pa.array([v] * n, type=typ))
    return pa.RecordBatch.from_arrays(arrays, schema=UNIFIED_SCHEMA)


def _f(x):
    """JSON-safe scalar."""
    if isinstance(x, (np.floating, float)):
        return None if not np.isfinite(x) else float(x)
    if isinstance(x, np.integer):
        return int(x)
    return x


def process_tile(content: bytes, bronze_path: str, cfg: SilverV2Config, *, source_mtime_ms=None,
                 reference=None) -> list[pa.RecordBatch]:  # fmt: skip
    t0 = time.perf_counter()
    sha = hashlib.sha256(content).hexdigest()
    common = {**tile_keys(bronze_path), "source_sha256": sha, "file_length": len(content),
              "source_mtime_ms": source_mtime_ms, "parser_version": PARSER_VERSION,
              "silver_v2_version": SILVER_V2_VERSION, "config_id": cfg.config_id}  # fmt: skip
    try:
        t = parse_opus(content)
        missing = {"AB", "ScSm", "ScRf"} - t.channels.keys()
        if missing:
            raise OpusFormatError("MISSING_CHANNELS", ",".join(sorted(missing)))
    except OpusFormatError as e:
        return [_batch(1, {**common, "record_type": "quarantine", "quarantine_code": e.code,
                           "quarantine_detail": str(e)})]  # fmt: skip
    t1 = time.perf_counter()

    ab, sm, rf = t.channels["AB"], t.channels["ScSm"], t.channels["ScRf"]
    axis = t.wavenumbers
    n = t.npx * t.npy
    idx = np.arange(n, dtype=np.int32)
    rows, cols = np.divmod(idx, np.int32(t.npx))

    flags_v1 = v1_flags(ab, sm, rf)  # Silver v1 contract (always)
    if not cfg.quality_enabled:  # benchmark common stage: decode + v1 flags + lineage only
        pix = {**common, "record_type": "pixel", "spectrum_id": [t.spectrum_id(i) for i in range(n)],
               "pixel_index": idx, "pixel_row": rows.astype(np.int32), "pixel_col": cols.astype(np.int32),
               "cube_row": (t.npy - 1 - rows).astype(np.int32), "n_points": np.int32(t.n_points),
               "first_wavenumber_cm1": float(t.first_wavenumber), "last_wavenumber_cm1": float(t.last_wavenumber),
               "absorbance": _list_f32(ab), "sample_single_channel": _list_f32(sm),
               "reference_single_channel": _list_f32(rf), "qc_flags": flags_v1}  # fmt: skip
        t2 = time.perf_counter()
        return [
            _batch(n, pix),
            _batch(1, _tile_record(t, common, {"quality_enabled": False}, t0, t1, t2)),
        ]

    # existing rules (reproduced exactly)
    gm = spectrum_metrics(ab, axis, high_ab=cfg.qc.high_ab_threshold)
    gold_status, gold_flags = classify(gm, cfg.qc)
    bd = cfg.baseline_detector
    sref = spatial_reference(ab, rows, cols, bd.size)
    ok_ab = np.isfinite(ab).all(axis=1)
    rscale = robust_scale(ab) if ok_ab.sum() >= 10 else None
    base = {}
    for m in bd.methods:
        try:
            base[m] = dashboard_score(ab, rows, cols, m, k=bd.k, size=bd.size, threshold=bd.threshold,
                                      shape_only=bd.shape_only, spatial=sref, scale=rscale)  # fmt: skip
        except ValueError as e:  # < 10 complete spectra: scores undefined, recorded as null
            base[m] = {"score": np.full(n, np.nan), "robust_z": np.full(n, np.nan),
                       "flagged": np.zeros(n, bool), "notes": [str(e)]}  # fmt: skip
    # enhanced (experimental)
    q = tile_quality(
        ab, sm, rf, axis, rows, cols, cfg.enhanced, gold_metrics=gm, spatial_ref=sref, robust=rscale
    )
    sub = subtract_tile(ab, rows, cols, axis, reference, cfg.subtraction)
    t2 = time.perf_counter()

    gold_counts = {
        s: int((gold_status == s).sum()) for s in ("ELIGIBLE", "WARNING", "EXCLUDED", "INVALID")
    }
    summary = {
        **{k: _f(v) for k, v in q["tile"].items() if k != "reason_counts"},
        "reason_counts": q["tile"]["reason_counts"],
        "gold_status_counts": gold_counts,
        "v1_flag_counts": {f: int(sum(f in x for x in flags_v1)) for f in
                           ("NONFINITE_VALUES", "AB_ABOVE_2_5", "AB_BELOW_NEG_0_1", "NONPOSITIVE_SINGLE_CHANNEL")},
        "baseline_flag_counts": {m: int(base[m]["flagged"].sum()) for m in base},
        "baseline_notes": {m: base[m]["notes"][:5] for m in base},
        "subtraction_status": sub["status"],
        "subtraction_detail": sub["detail"],
        "subtraction_setting": cfg.subtraction.setting_id,
    }  # fmt: skip

    corrected = None
    change = None
    if sub["corrected"] is not None:
        corrected = _list_f32(sub["corrected"])
        keep = axis >= cfg.subtraction.axis_low_cm1
        change = np.sqrt(np.mean((sub["corrected"] - ab[:, keep]) ** 2, axis=1)).astype(np.float64)

    pix = {
        **common, "record_type": "pixel",
        "spectrum_id": [t.spectrum_id(i) for i in range(n)],
        "pixel_index": idx, "pixel_row": rows.astype(np.int32), "pixel_col": cols.astype(np.int32),
        "cube_row": (t.npy - 1 - rows).astype(np.int32),
        "n_points": np.int32(t.n_points), "first_wavenumber_cm1": float(t.first_wavenumber),
        "last_wavenumber_cm1": float(t.last_wavenumber),
        "absorbance": _list_f32(ab), "sample_single_channel": _list_f32(sm),
        "reference_single_channel": _list_f32(rf), "qc_flags": flags_v1,
        "n_nonfinite": gm["n_nonfinite"].astype(np.int32),
        **{m: np.asarray(gm[m], np.float64) for m in GOLD_METRICS},
        "gold_status": [str(s) for s in gold_status], "gold_flags": gold_flags,
        **{f"{m}_score": base[m]["score"] for m in base}, **{f"{m}_z": base[m]["robust_z"] for m in base},
        **{f"{m}_flag": np.asarray(base[m]["flagged"], bool) for m in base},
        **{m: np.asarray(q["pixel"][m], np.float64) for m in ENHANCED_METRICS},
        **{m: np.asarray(q["pixel"][m], np.int32) for m in ENHANCED_INTS},
        "reason_codes": q["codes"], "artifact_candidate": np.asarray(q["pixel"]["artifact_candidate"], bool),
        "subtraction_status": sub["status"], "subtraction_reference_id": sub["reference_id"],
        "subtraction_method": sub["method"], "corrected_absorbance": corrected,
        "subtraction_change_rms": change,
    }  # fmt: skip
    pixel_batch = _batch(n, pix)
    return [pixel_batch, _batch(1, _tile_record(t, common, summary, t0, t1, t2))]


def _tile_record(t, common: dict, summary: dict, t0: float, t1: float, t2: float) -> dict:
    p = t.params
    t3 = time.perf_counter()
    return {
        **common, "record_type": "tile",
        "sample_name": p.get("sample", {}).get("SNM"), "acquired_date": p["data_ScSm"].get("DAT"),
        "acquired_time": p["data_ScSm"].get("TIM"), "instrument": p.get("instrument", {}).get("INS"),
        "detector": p.get("optics", {}).get("DTC"), "resolution_cm1": p.get("acquisition", {}).get("RES"),
        "n_scans": p.get("acquisition", {}).get("NSS"), "pixel_pitch_x_um": p["data_ScSm"].get("DDX"),
        "pixel_pitch_y_um": p["data_ScSm"].get("DDY"), "npx": t.npx, "npy": t.npy, "n_points": t.n_points,
        "first_wavenumber_cm1": float(t.first_wavenumber), "last_wavenumber_cm1": float(t.last_wavenumber),
        "params_json": json.dumps(p, sort_keys=True, default=str),
        "unparsed_blocks_json": json.dumps(t.unparsed_blocks),
        "tile_summary_json": json.dumps(summary, sort_keys=True),
        "decode_ms": 1e3 * (t1 - t0), "qc_ms": 1e3 * (t2 - t1), "arrow_ms": 1e3 * (t3 - t2),
    }  # fmt: skip
