"""Sample Registry: one canonical identity record per laboratory sample (local sources only).

Sources, in order of trust:
  1. Instrument metadata  - OPUS parameters stored in each tile (sample name SNM, date DAT/TIM, instrument INS,
                            operator CNM, experiment EXP). Available for every Silver tile's sample name
                            (silver_tiles_v4.sample_name) and, in full, for OPUS files present on this computer.
  2. Project manifests    - Google Drive inventory (reports/google_drive_inventory.csv), Silver tile lineage.
  3. Processing records   - full-Silver QC profile (reports/phase4_silver_profile.json), Gold exclusion policy.
  4. Folder/file names    - used ONLY as clues. Their parts are reported as "filename clue (unverified)".

Nothing here interprets an identifier as a date, a place or a sample type unless a source records it.
Original identifiers are preserved exactly (including spellings such as "Owytee").
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

VERIFIED = "verified (instrument metadata)"
MANIFEST = "verified (project manifest)"
DERIVED = "computed (project processing record)"
CLUE = "filename clue (unverified interpretation)"
UNKNOWN = "not recorded in any local source"

FOLDER_RE = re.compile(
    r"^(?P<num>\d{6})_(?P<field>RN\d{4}-\d+)(?:_(?P<desc>.+?))?_(?P<rep>Rep\d+)$"
)
TILE_RE = re.compile(r"^(?P<base>.+)_reg(?P<region>\d+)_(?P<tile>\d+)$")


@dataclass(frozen=True)
class Fact:
    """One statement about a sample, with where it came from and how far it can be trusted."""

    field: str
    value: str
    source: str
    status: str  # VERIFIED | MANIFEST | DERIVED | CLUE | UNKNOWN


@dataclass
class TileRecord:
    tile_id: str  # SHA-256 of the original OPUS file (stable)
    sample_id: str
    folder: str
    region: int | None
    tile_number: int | None
    file_name: str
    bronze_path: str
    instrument_sample_name: str | None
    npx: int | None = None
    npy: int | None = None
    n_points: int | None = None
    wn_max_cm1: float | None = None
    wn_min_cm1: float | None = None
    resolution_cm1: float | None = None
    n_scans: int | None = None
    drive_file_id: str | None = None
    s3_version_id: str | None = None
    checksum_match: bool | None = None
    in_local_slice: bool = False
    slice_stratum: str | None = None

    @property
    def display_name(self) -> str:
        reg = f"Region {self.region}" if self.region is not None else "region not recorded"
        t = f"Tile {self.tile_number}" if self.tile_number is not None else self.file_name
        return f"{t} · {reg}"


@dataclass
class SampleRecord:
    sample_id: str  # exact leading identifier, e.g. "261008"
    folder: str  # exact original Drive folder name
    facts: list[Fact] = field(default_factory=list)
    aliases: list[str] = field(default_factory=list)
    file_counts: dict[str, int] = field(default_factory=dict)  # extension -> count in Drive
    n_regions_in_drive: int = 0
    expected_opus_files: int = 0  # .0 files listed in the Drive inventory (the expected inventory)
    tiles: list[TileRecord] = field(default_factory=list)  # parsed Silver tiles
    n_spectra_silver: int = 0
    qc_status_counts: dict[str, int] = field(
        default_factory=dict
    )  # full Silver, measured in Phase 4
    stages: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    gold_status: str = ""
    ambiguous_with: list[str] = field(default_factory=list)

    @property
    def display_name(self) -> str:
        code = self.fact("Field code")
        rep = self.fact("Replicate")
        extra = " · ".join(v for v in (code, rep) if v)
        return f"Sample {self.sample_id}" + (f" ({extra})" if extra else "")

    def fact(self, name: str) -> str | None:
        for f in self.facts:
            if f.field == name:
                return f.value
        return None

    def facts_by_status(self, status: str) -> list[Fact]:
        return [f for f in self.facts if f.status == status]

    @property
    def local_tiles(self) -> list[TileRecord]:
        return [t for t in self.tiles if t.in_local_slice]

    def tile(self, tile_id: str) -> TileRecord | None:
        return next((t for t in self.tiles if t.tile_id == tile_id), None)


@dataclass
class SearchHit:
    sample_id: str
    tile_id: str | None
    matched_on: str
    text: str


class SampleRegistry:
    def __init__(
        self, samples: dict[str, SampleRecord], uploads: dict[str, SampleRecord] | None = None
    ):
        self.samples = samples
        self.uploads = uploads or {}

    # ------------------------------------------------------------------ lookup
    def all(self) -> list[SampleRecord]:
        return [*self.samples.values(), *self.uploads.values()]

    def get(self, key: str) -> SampleRecord | None:
        """Exact lookup by sample id, original folder name or verified alias. None if unknown/ambiguous."""
        hits = self.resolve(key)
        return hits[0] if len(hits) == 1 else None

    def resolve(self, key: str) -> list[SampleRecord]:
        """All records whose id / folder / alias equals `key` exactly (case-insensitive)."""
        k = str(key).strip().lower()
        if not k:
            return []
        out = []
        for r in self.all():
            names = {r.sample_id.lower(), r.folder.lower(), *(a.lower() for a in r.aliases)}
            if k in names:
                out.append(r)
        return out

    def find_tile(self, tile_id: str) -> tuple[SampleRecord, TileRecord] | None:
        for r in self.all():
            t = r.tile(tile_id)
            if t is not None:
                return r, t
        return None

    # ------------------------------------------------------------------ search
    def search(self, query: str, limit: int = 25) -> list[SearchHit]:
        """Substring search over ids, aliases, file names, tile ids, instrument metadata and known issues."""
        q = str(query).strip().lower()
        if len(q) < 2:
            return []
        hits: list[SearchHit] = []
        for r in self.all():
            fields = [("sample id", r.sample_id), ("folder name", r.folder),
                      *(("alias", a) for a in r.aliases),
                      *((f"metadata: {f.field}", f.value) for f in r.facts),
                      *(("known issue", lim) for lim in r.limitations)]  # fmt: skip
            for where, text in fields:
                if q in str(text).lower():
                    hits.append(SearchHit(r.sample_id, None, where, str(text)))
                    break
            for t in r.tiles:
                for where, text in (("tile file", t.file_name), ("tile id", t.tile_id),
                                    ("instrument sample name", t.instrument_sample_name or ""),
                                    ("Drive file id", t.drive_file_id or "")):  # fmt: skip
                    if text and q in text.lower():
                        hits.append(SearchHit(r.sample_id, t.tile_id, where, text))
                        break
                if len(hits) >= limit:
                    return hits
        return hits[:limit]


# ---------------------------------------------------------------------- building
def parse_folder(folder: str) -> dict[str, str | None]:
    """Split an original folder name into candidate parts. Every part is a CLUE, never a verified fact."""
    m = FOLDER_RE.match(folder)
    if not m:
        return {
            "num": folder.split("_", 1)[0] if "_" in folder else folder,
            "field": None,
            "desc": None,
            "rep": None,
        }
    return m.groupdict()


def parse_tile_name(name: str) -> tuple[int | None, int | None]:
    m = TILE_RE.match(name)
    return (int(m["region"]), int(m["tile"])) if m else (None, None)


def build_registry(inventory: pd.DataFrame, tiles: pd.DataFrame, profile: dict, local_slice: pd.DataFrame | None,
                   opus_meta: dict[str, dict], excluded_prefixes: tuple[str, ...] = ()) -> SampleRegistry:  # fmt: skip
    """Pure function: build the registry from already-loaded local tables (testable without files)."""
    inv = inventory.copy()
    inv["folder"] = inv.relative_path.str.split("/").str[0]
    inv = inv[inv.relative_path.str.contains("/")]  # top-level loose files are not samples
    tiles = tiles.copy() if len(tiles) else pd.DataFrame(columns=["bronze_path"])
    if len(tiles):
        tiles["folder"] = tiles.bronze_path.str.split("/").str[0]
    sl = (
        local_slice
        if local_slice is not None
        else pd.DataFrame(columns=["source_sha256", "stratum"])
    )
    strata = dict(zip(sl.source_sha256, sl.stratum, strict=False)) if len(sl) else {}
    status_by_sample = profile.get("status_by_sample", {}) if profile else {}

    samples: dict[str, SampleRecord] = {}
    by_num: dict[str, list[str]] = {}
    for folder, g in inv.groupby("folder"):
        parts = parse_folder(folder)
        num = parts["num"]
        by_num.setdefault(num, []).append(folder)
        rec = SampleRecord(sample_id=num, folder=folder)
        rec.facts.append(Fact("Original folder name", folder, "Google Drive inventory", MANIFEST))
        rec.facts.append(
            Fact("Sample identifier", num, "leading part of the Drive folder name", MANIFEST)
        )
        rec.facts.append(Fact("Meaning of the identifier", "No naming convention is documented locally; it is not "
                              "interpreted as a date or a site code.", "documentation search", UNKNOWN))  # fmt: skip
        if parts["field"]:
            rec.facts.append(Fact("Field code", parts["field"], "Drive folder name", CLUE))
        if parts["rep"]:
            rec.facts.append(Fact("Replicate", parts["rep"], "Drive folder name", CLUE))
        if parts["desc"]:
            rec.facts.append(Fact("Descriptive text in folder name", parts["desc"].replace("_", " "),
                                  "Drive folder name (not confirmed by any instrument or lab record)", CLUE))  # fmt: skip
        ext = g.extension.fillna("").str.lstrip(".")
        rec.file_counts = {k or "(none)": int(v) for k, v in ext.value_counts().items()}
        regs = g.relative_path.str.extract(r"_reg(\d+)(?:/|_)")[0].dropna().astype(int).unique()
        rec.n_regions_in_drive = int(len(regs))
        rec.expected_opus_files = int(rec.file_counts.get("0", 0))
        if "modified_time" in g:
            mod = pd.to_datetime(g.modified_time, errors="coerce", utc=True).dropna()
            if len(mod):
                rec.facts.append(Fact("File modification dates in Drive",
                                      f"{mod.min():%Y-%m-%d} to {mod.max():%Y-%m-%d}",
                                      "Google Drive inventory (when files were last saved, not when measured)", MANIFEST))  # fmt: skip
        # Silver tiles for this folder
        tg = tiles[tiles.folder == folder] if len(tiles) else tiles
        for r in tg.itertuples():
            fname = r.bronze_path.rsplit("/", 1)[-1]
            region, tnum = parse_tile_name(fname.removesuffix(".0"))
            rec.tiles.append(TileRecord(
                tile_id=r.source_sha256, sample_id=num, folder=folder, region=region, tile_number=tnum,
                file_name=fname, bronze_path=r.bronze_path, instrument_sample_name=getattr(r, "sample_name", None),
                npx=_i(getattr(r, "npx", None)), npy=_i(getattr(r, "npy", None)), n_points=_i(getattr(r, "n_points", None)),
                wn_max_cm1=_f(getattr(r, "first_wavenumber_cm1", None)), wn_min_cm1=_f(getattr(r, "last_wavenumber_cm1", None)),
                resolution_cm1=_f(getattr(r, "resolution_cm1", None)), n_scans=_i(getattr(r, "n_scans", None)),
                drive_file_id=getattr(r, "drive_file_id", None), s3_version_id=getattr(r, "s3_version_id", None),
                checksum_match=bool(r.phase2_sha256_match) if hasattr(r, "phase2_sha256_match") else None,
                in_local_slice=r.source_sha256 in strata, slice_stratum=strata.get(r.source_sha256)))  # fmt: skip
        rec.tiles.sort(key=lambda t: (t.region or 0, t.tile_number or 0))
        inst_names = sorted(
            {t.instrument_sample_name for t in rec.tiles if t.instrument_sample_name}
        )
        bases = sorted({m["base"] for n in inst_names if (m := TILE_RE.match(n))})
        if bases:
            rec.facts.append(Fact("Sample name recorded by the instrument", ", ".join(bases),
                                  f"OPUS sample-name field (SNM) of {len(inst_names):,} tiles", VERIFIED))  # fmt: skip
            rec.aliases.extend(bases)
        if rec.tiles:
            res = {t.resolution_cm1 for t in rec.tiles}
            scans = {t.n_scans for t in rec.tiles}
            rec.facts.append(Fact("Spectral resolution", ", ".join(f"{x:g} cm⁻¹" for x in sorted(res) if x is not None),
                                  "OPUS acquisition parameters (Silver tile table)", VERIFIED))  # fmt: skip
            rec.facts.append(Fact("Scans averaged per spectrum", ", ".join(str(x) for x in sorted(s for s in scans if s is not None)),
                                  "OPUS acquisition parameters (Silver tile table)", VERIFIED))  # fmt: skip
        meta = opus_meta.get(folder)
        if meta:
            for k, label in (("instrument", "Instrument"), ("detector", "Detector"), ("date", "Acquisition date (one tile)"),
                             ("operator", "Operator recorded in the instrument file"), ("experiment", "Instrument method file")):  # fmt: skip
                if meta.get(k):
                    rec.facts.append(
                        Fact(
                            label,
                            str(meta[k]),
                            f"OPUS parameters of local file {meta['file']}",
                            VERIFIED,
                        )
                    )
        else:
            rec.facts.append(Fact("Acquisition date, instrument, operator",
                                  "Recorded inside the original OPUS files, but no file from this sample is stored on this "
                                  "computer, so they are not shown." if rec.expected_opus_files else
                                  "No OPUS files exist for this sample.", "local file check", UNKNOWN))  # fmt: skip
        for k in ("Sample type", "Collection location", "Collection date"):
            rec.facts.append(
                Fact(k, "Not recorded in any local laboratory metadata", "local sources", UNKNOWN)
            )
        # QC and stages
        rec.qc_status_counts = {k: int(v) for k, v in status_by_sample.get(folder, {}).items()}
        rec.n_spectra_silver = int(sum(rec.qc_status_counts.values()))
        rec.stages = ["Google Drive original"]
        if len(g):
            rec.stages.append("Bronze (S3 copy, checksum-verified)")
        if rec.tiles:
            rec.stages.append("Silver (decoded spectra)")
        excluded = any(folder.startswith(p) for p in excluded_prefixes)
        if excluded:
            rec.gold_status = "Excluded from Gold by policy"
            rec.limitations.append(
                "No original OPUS (.0) files: only hyperspectral cubes (HDF5) and NPZ exports, whose cube keeps a single "
                "reference scan; absorbance cannot be validated, so the sample is excluded from Silver absorbance and Gold "
                "until the lab supplies the originals.")  # fmt: skip
        elif rec.tiles:
            rec.stages.append("Gold (trial pilot only, not lab-approved)")
            rec.gold_status = "Trial pilot only; full Gold run awaits laboratory approval"
        else:
            rec.gold_status = "No Silver spectra"
        if rec.expected_opus_files and len(rec.tiles) < rec.expected_opus_files:
            missing = rec.expected_opus_files - len(rec.tiles)
            rec.limitations.append(f"{missing} of {rec.expected_opus_files} OPUS files could not be decoded "
                                   "(quarantined in Silver as truncated).")  # fmt: skip
        if rec.local_tiles:
            rec.stages.append(f"Local dashboard slice ({len(rec.local_tiles)} tiles)")
        rec.limitations.append(
            "No laboratory-approved reference library: polymer identification is not available."
        )
        samples[folder] = rec

    # duplicate numeric ids -> mark ambiguous and key by folder
    out: dict[str, SampleRecord] = {}
    for num, folders in by_num.items():
        for fo in folders:
            rec = samples[fo]
            if len(folders) > 1:
                rec.ambiguous_with = [f for f in folders if f != fo]
                out[fo] = rec
            else:
                out[num] = rec
    return SampleRegistry(out)


def _i(x):
    return None if x is None or pd.isna(x) else int(x)


def _f(x):
    return None if x is None or pd.isna(x) else float(x)


def opus_metadata(path: Path) -> dict | None:
    """Selected instrument metadata from a local OPUS file (validated reader; None if unreadable)."""
    from ftir_platform.opus import OpusFormatError, parse_opus

    try:
        t = parse_opus(path.read_bytes())
    except (OpusFormatError, ValueError, OSError):
        return None
    p = t.params
    smp, ins, opt = p.get("sample", {}), p.get("instrument", {}), p.get("optics", {})
    dat = next((v.get("DAT") for k, v in p.items() if k.startswith("data_") and v.get("DAT")), None)
    tim = next((v.get("TIM") for k, v in p.items() if k.startswith("data_") and v.get("TIM")), None)
    return {"file": path.name, "sample_name": smp.get("SNM"), "operator": smp.get("CNM"),
            "experiment": smp.get("EXP"), "instrument": ins.get("INS") or opt.get("MIC"),
            "detector": opt.get("DTC"), "date": f"{dat} {tim}" if dat else None}  # fmt: skip


def upload_record(
    name: str, n_spectra: int, file_type: str, sha256: str, value_kind: str
) -> SampleRecord:
    """Temporary registry entry for a file uploaded in this browser session (never persisted)."""
    rec = SampleRecord(sample_id=f"upload:{sha256[:12]}", folder=name)
    rec.facts = [Fact("Uploaded file name", name, "this browser session", MANIFEST),
                 Fact("File fingerprint (SHA-256)", sha256, "computed on upload", DERIVED),
                 Fact("File type", file_type, "upload validator", DERIVED),
                 Fact("Measurement type", value_kind, "file header or user choice", DERIVED),
                 Fact("Sample type, location, date", "Not provided with the upload", "upload", UNKNOWN)]  # fmt: skip
    rec.aliases = [name]
    rec.n_spectra_silver = 0
    rec.stages = ["Uploaded to this computer only (temporary)"]
    rec.gold_status = "Not processed"
    rec.limitations = ["Temporary: not part of Bronze, Silver or Gold, and not checked by the project pipeline.",
                       "No laboratory-approved reference library: polymer identification is not available."]  # fmt: skip
    rec.file_counts = {file_type: 1}
    rec.facts.append(Fact("Spectra in file", f"{n_spectra:,}", "upload validator", DERIVED))
    return rec
