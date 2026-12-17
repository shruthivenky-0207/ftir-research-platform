"""Bruker OPUS reader for LUMOS-II FPA imaging tiles (multi-spectrum "3-D" data blocks).

Dependencies: standard library + numpy only, so it runs unchanged on Databricks serverless.

Validated on 2026-11-09 against real Riverbed files:
- AB == log10(ScRf / ScSm) element-wise for all 1024 pixels (max |diff| < 2e-7, float32 precision)
- ScSm / ScRf == the derived *_FPA_trans.hdf5 cube (sample/k, reference/0) exactly, after a
  vertical flip of the 32x32 grid (cube[y] == tile[NPY-1-y])

Values are returned exactly as stored (float32). No baseline, smoothing, or unit
conversion is applied.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass, field

import numpy as np

MAGIC = bytes.fromhex("0a0afefe")
PARSER_VERSION = "ftir_platform.opus/1.0.0"

# Data-block type codes (low 16 bits) -> channel. Identities proven by the AB identity check.
CHANNELS = {0x0407: "ScSm", 0x040B: "ScRf", 0x100F: "AB"}
PARAM_FLAG = 0x10  # parameter block for data block T has type T | 0x10
NAMED_PARAM_BLOCKS = {
    0x40000020: "instrument_ref",
    0x40000028: "instrument",
    0x40000030: "acquisition",
    0x40000038: "acquisition_ref",
    0x40000040: "fourier_transform",
    0x40000048: "fourier_transform_ref",
    0x40000060: "optics",
    0x40000068: "optics_ref",
    0x400000A0: "sample",
}


class OpusFormatError(ValueError):
    """File is not a parseable OPUS FPA tile. `code` is a stable quarantine reason."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


@dataclass
class OpusTile:
    source_sha256: str
    n_points: int
    first_wavenumber: float  # FXV (cm^-1), as recorded
    last_wavenumber: float  # LXV (cm^-1), as recorded
    npx: int
    npy: int
    channels: dict[str, np.ndarray]  # name -> (npx*npy, n_points) float32, instrument order
    params: dict[str, dict] = field(default_factory=dict)
    unparsed_blocks: list[dict] = field(default_factory=list)

    @property
    def wavenumbers(self) -> np.ndarray:
        """OPUS axis definition: NPT evenly spaced points from FXV to LXV (descending here)."""
        return np.linspace(self.first_wavenumber, self.last_wavenumber, self.n_points)

    def spectrum_id(self, pixel_index: int) -> str:
        return hashlib.sha256(f"{self.source_sha256}:{pixel_index}".encode()).hexdigest()


def _read_params(buf: bytes, off: int, length: int) -> dict:
    out, p, end = {}, off, off + length
    while p + 8 <= end:
        name = buf[p : p + 4].split(b"\0")[0].decode("latin-1")
        if name == "END":
            break
        typ, size = struct.unpack_from("<HH", buf, p + 4)
        raw = buf[p + 8 : p + 8 + size * 2]
        if typ == 0:
            val = struct.unpack_from("<i", raw)[0]
        elif typ == 1:
            val = struct.unpack_from("<d", raw)[0]
        else:
            val = raw.split(b"\0")[0].decode("latin-1", "replace")
        out[name] = val
        p += 8 + size * 2
    return out


def _read_series(buf: bytes, off: int, length: int) -> np.ndarray:
    if length < 20:
        raise OpusFormatError("DATA_BLOCK_TOO_SMALL")
    version, n, first, data_size, info_size = struct.unpack_from("<5i", buf, off)
    stride = data_size + info_size
    if version != 0 or n <= 0 or data_size % 4 or first + n * stride > length:
        raise OpusFormatError(
            "UNSUPPORTED_DATA_SERIES", f"v={version} n={n} first={first} ds={data_size}"
        )
    return np.stack(
        [np.frombuffer(buf, "<f4", data_size // 4, off + first + i * stride) for i in range(n)]
    )


def parse_opus(buf: bytes, *, check_ab_identity: bool = True, ab_tol: float = 1e-5) -> OpusTile:
    if buf[:4] != MAGIC:
        raise OpusFormatError("BAD_MAGIC", buf[:4].hex())
    if len(buf) < 24:
        raise OpusFormatError("TRUNCATED_HEADER")
    _, first_dir, max_blocks, n_blocks = struct.unpack_from("<dIII", buf, 4)
    if not 0 < n_blocks <= max_blocks or first_dir + 12 * n_blocks > len(buf):
        raise OpusFormatError("BAD_DIRECTORY", f"n_blocks={n_blocks}")
    blocks = [struct.unpack_from("<IiI", buf, first_dir + 12 * i) for i in range(n_blocks)]
    blocks = [(t, n4 * 4, o) for t, n4, o in blocks]
    for t, ln, o in blocks:
        if o + ln > len(buf):
            raise OpusFormatError("BLOCK_PAST_EOF", f"type=0x{t:08x}")

    by_type = {t: (o, ln) for t, ln, o in blocks}
    data_types = [t for t in by_type if (t & 0xFFFF) in CHANNELS]
    if not data_types:
        raise OpusFormatError("NO_SPECTRAL_DATA", f"{n_blocks} block(s), none spectral")

    channels, params, unparsed = {}, {}, []
    axis = None
    for t in data_types:
        name = CHANNELS[t & 0xFFFF]
        if (t | PARAM_FLAG) not in by_type:
            raise OpusFormatError("MISSING_DATA_PARAMS", name)
        dp = _read_params(buf, *by_type[t | PARAM_FLAG])
        params[f"data_{name}"] = dp
        if dp.get("DXU") != "WN":
            raise OpusFormatError("UNEXPECTED_X_UNIT", f"{name}: {dp.get('DXU')}")
        this_axis = (dp["NPT"], dp["FXV"], dp["LXV"], dp.get("NPX", 1), dp.get("NPY", 1))
        if axis is None:
            axis = this_axis
        elif this_axis != axis:
            raise OpusFormatError("AXIS_MISMATCH_BETWEEN_CHANNELS", name)
        arr = _read_series(buf, *by_type[t])
        if arr.shape != (axis[3] * axis[4], axis[0]):
            raise OpusFormatError("SHAPE_MISMATCH", f"{name}: {arr.shape} vs {axis}")
        channels[name] = arr

    known = set(data_types) | {t | PARAM_FLAG for t in data_types}
    for t, ln, o in blocks:
        if t in NAMED_PARAM_BLOCKS:
            params[NAMED_PARAM_BLOCKS[t]] = _read_params(buf, o, ln)
        elif t not in known:
            unparsed.append({"type": f"0x{t:08x}", "offset": o, "length": ln})

    if check_ab_identity and {"AB", "ScSm", "ScRf"} <= channels.keys():
        with np.errstate(divide="ignore", invalid="ignore"):
            calc = np.log10(
                channels["ScRf"].astype(np.float64) / channels["ScSm"].astype(np.float64)
            )
        diff = np.abs(calc - channels["AB"])
        finite = np.isfinite(calc)
        if finite.any() and float(np.max(diff[finite])) > ab_tol:
            raise OpusFormatError("AB_INCONSISTENT_WITH_SINGLE_CHANNELS", f"{np.max(diff):.3g}")

    npt, fxv, lxv, npx, npy = axis
    return OpusTile(
        source_sha256=hashlib.sha256(buf).hexdigest(),
        n_points=npt,
        first_wavenumber=fxv,
        last_wavenumber=lxv,
        npx=npx,
        npy=npy,
        channels=channels,
        params=params,
        unparsed_blocks=unparsed,
    )
