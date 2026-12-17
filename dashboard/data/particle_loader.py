"""Particle-level Gold data (Gavin's dashboard rules) for the lab explorer. Read-only, no network.

Source: the Gold dashboard bundle data/ folder, built by the Gold v2 job from the ftir_gold
tables: Gavin's released dataset (verbatim) + new Bronze samples processed with his exact rules
(ftir_platform.gavin, parity-verified against his commit 310f7e8).

Location of data/: GOLD_PARTICLE_DIR, else <FTIR_BUNDLE_DIR>/../data (Gold bundle), else nothing (pages explain).
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from ftir_platform.gavin import GAVIN_COMMIT, RULES_VERSION
from ftir_platform.gavin import rules as R


def data_dir() -> Path | None:
    if os.environ.get("GOLD_PARTICLE_DIR"):
        return Path(os.environ["GOLD_PARTICLE_DIR"])
    b = os.environ.get("FTIR_BUNDLE_DIR")
    if b and (Path(b).parent / "data/.cache/particles.parquet").exists():
        return Path(b).parent / "data"
    return None


def available() -> bool:
    d = data_dir()
    return d is not None and (d / ".cache/particles.parquet").exists()


def _strings(df: pd.DataFrame) -> pd.DataFrame:
    for c in df.columns:
        if isinstance(df[c].dtype, pd.StringDtype) or str(df[c].dtype) == "str":
            df[c] = df[c].astype(object).where(df[c].notna(), None)
    return df


@lru_cache(maxsize=1)
def particles() -> pd.DataFrame:
    df = _strings(pd.read_parquet(data_dir() / ".cache/particles.parquet"))
    df["is_plastic"] = df["is_plastic"].astype("boolean")
    return df


@lru_cache(maxsize=1)
def region_registry() -> pd.DataFrame:
    return _strings(pd.read_parquet(data_dir() / ".cache/region_registry.parquet"))


@lru_cache(maxsize=1)
def sample_summary() -> pd.DataFrame:
    return R.build_sample_summary(particles())


@lru_cache(maxsize=1)
def locations_geo() -> pd.DataFrame:
    p = data_dir() / "master_sheets/locations_geo.csv"
    g = (
        pd.read_csv(p)
        if p.exists()
        else pd.DataFrame(columns=["location", "lat", "lon", "country", "note"])
    )
    return g


@lru_cache(maxsize=1)
def positions() -> pd.DataFrame:
    p = data_dir() / "master_sheets/positions.parquet"
    return _strings(pd.read_parquet(p)) if p.exists() else pd.DataFrame()


@lru_cache(maxsize=1)
def class_probabilities() -> pd.DataFrame:
    p = data_dir() / "master_sheets/raw_preds.parquet"
    return _strings(pd.read_parquet(p)) if p.exists() else pd.DataFrame()


@lru_cache(maxsize=1)
def load_log() -> list[str]:
    p = data_dir() / ".cache/load_log.json"
    return json.loads(p.read_text()) if p.exists() else []


@lru_cache(maxsize=1)
def _grids() -> dict[int, np.ndarray]:
    g = pd.read_parquet(data_dir() / "ftir/grids.parquet")
    return {int(r.grid_id): np.asarray(r.wavenumber, dtype=np.float64) for r in g.itertuples()}


@lru_cache(maxsize=48)
def _spectra_pack(location: str) -> pd.DataFrame:
    p = data_dir() / "ftir" / f"{location}.parquet"
    return _strings(pd.read_parquet(p)) if p.exists() else pd.DataFrame()


def spectrum(
    location: str, sample: str, region: int, particle_id: int
) -> tuple[np.ndarray, np.ndarray] | None:
    """Particle FTIR spectrum (background-subtracted upstream; absorbance) decoded from the 16-bit pack."""
    pack = _spectra_pack(location)
    if pack.empty:
        return None
    hit = pack[
        (pack["sample"] == sample)
        & (pack["region"] == region)
        & (pack["particle_id"] == particle_id)
    ]
    if hit.empty:
        return None
    r = hit.iloc[0]
    y = float(r.offset) + np.asarray(r.y, dtype=np.float64) * float(r.scale)
    return _grids()[int(r.grid_id)], y


def spectra_for(
    location: str, keys: pd.DataFrame, limit: int = 300
) -> list[tuple[dict, np.ndarray, np.ndarray]]:
    pack = _spectra_pack(location)
    if pack.empty or keys.empty:
        return []
    m = pack.merge(keys[["sample", "region", "particle_id", "polymer"]].drop_duplicates(),
                   on=["sample", "region", "particle_id"])  # fmt: skip
    out = []
    for r in m.head(limit).itertuples():
        out.append(({"sample": r.sample, "region": r.region, "particle_id": r.particle_id, "polymer": r.polymer},
                    _grids()[int(r.grid_id)], float(r.offset) + np.asarray(r.y, np.float64) * float(r.scale)))  # fmt: skip
    return out


def region_dir(location: str, sample: str, region: int) -> Path | None:
    base = data_dir() / "previews" / location / sample
    if not base.is_dir():
        return None
    for d in base.iterdir():
        m = R.REGION_DIR_RE.search(d.name)
        if d.is_dir() and m and int(m.group(1)) == int(region):
            return d
    return None


CHANNEL_FILES = {"Brightfield": "bf.jpg", "Fluorescence": "fluo.jpg", "Particle outlines": "outline.jpg",
                 "Particle instances": "instances.jpg"}  # fmt: skip


def region_images(location: str, sample: str, region: int) -> dict[str, Path]:
    d = region_dir(location, sample, region)
    if d is None:
        return {}
    out = {k: d / v for k, v in CHANNEL_FILES.items() if (d / v).exists()}
    if "Fluorescence" not in out and (d / "preview.jpg").exists():
        out["Fluorescence"] = d / "preview.jpg"
    return out


def provenance() -> dict:
    cur = {}
    for p in (data_dir().parent / "CURRENT.json",) if data_dir() else ():
        if p.exists():
            cur = json.loads(p.read_text())
    return {
        "rules": RULES_VERSION,
        "gavin_commit": GAVIN_COMMIT,
        "gold_run": cur.get("run_tag", "unknown"),
    }


# ----------------------------------------------------------------------------- particle passports
KEY = ["location", "sample", "region", "particle_id"]
NEW_SAMPLE_MARK = (
    "RN0706"  # samples processed from the original instrument records after the published release
)


def passport_id(sample: str, region: int, particle_id: int) -> str:
    """Stable, human-readable particle identifier: <sample>-R<region>-P<particle>."""
    return f"{sample}-R{int(region):02d}-P{int(particle_id):04d}"


def parse_passport_id(pid: str) -> tuple[str, int, int] | None:
    import re

    m = re.match(r"^(.+)-R(\d+)-P(\d+)$", pid.strip())
    return (m.group(1), int(m.group(2)), int(m.group(3))) if m else None


def particle(location: str, sample: str, region: int, particle_id: int) -> pd.Series | None:
    d = particles()
    hit = d[(d["location"] == location) & (d["sample"] == sample) & (d["region"] == int(region))
            & (d["particle_id"] == int(particle_id))]  # fmt: skip
    return hit.iloc[0] if len(hit) else None


def find_by_passport_id(pid: str) -> pd.Series | None:
    parsed = parse_passport_id(pid)
    if not parsed:
        return None
    sample, region, part = parsed
    d = particles()
    hit = d[(d["sample"] == sample) & (d["region"] == region) & (d["particle_id"] == part)]
    return hit.iloc[0] if len(hit) else None


def candidates(location: str, sample: str, region: int, particle_id: int) -> pd.DataFrame:
    """Every class probability reported by the classifier for one particle, highest first."""
    cp = class_probabilities()
    if cp.empty:
        return pd.DataFrame(columns=["polymer", "class_name", "probability"])
    row = cp[(cp["location"] == location) & (cp["sample"] == sample) & (cp["region"] == int(region))
             & (cp["run"] == int(particle_id))]  # fmt: skip
    if row.empty:
        return pd.DataFrame(columns=["polymer", "class_name", "probability"])
    r = row.iloc[0]
    cols = [c for c in cp.columns if c not in R.NON_POLYMER_COLS and c not in R.QUALITY_COLS]
    probs = pd.to_numeric(r[cols], errors="coerce").dropna().sort_values(ascending=False)
    return pd.DataFrame({"polymer": [R._abbr_for(c) for c in probs.index], "class_name": list(probs.index),
                         "probability": probs.to_numpy(dtype=float)})  # fmt: skip


def position(location: str, sample: str, region: int, particle_id: int) -> dict | None:
    """Particle centroid in segmentation-image pixels, with that image's size."""
    pos = positions()
    if pos.empty:
        return None
    hit = pos[(pos["location"] == location) & (pos["sample"] == sample) & (pos["region"] == int(region))
              & (pos["particle_id"] == int(particle_id))]  # fmt: skip
    if hit.empty:
        return None
    r = hit.iloc[0]
    return {
        "cx": float(r["cx"]),
        "cy": float(r["cy"]),
        "w": float(r["coco_w"]),
        "h": float(r["coco_h"]),
    }


def region_positions(location: str, sample: str, region: int) -> pd.DataFrame:
    pos = positions()
    if pos.empty:
        return pos
    return pos[
        (pos["location"] == location) & (pos["sample"] == sample) & (pos["region"] == int(region))
    ]


@lru_cache(maxsize=64)
def location_polymer_mean(
    location: str, polymer: str, limit: int = 300
) -> tuple[np.ndarray, np.ndarray, int] | None:
    """Mean absorbance of identified particles of one polymer at one location (most common grid only)."""
    d = particles()
    sel = d[(d["location"] == location) & (d["polymer"] == polymer) & R.likely_microplastic_mask(d)]
    rows = spectra_for(location, sel, limit=limit) if len(sel) else []
    if not rows:
        return None
    n_common = pd.Series([len(x) for _, x, _ in rows]).mode().iloc[0]
    use = [(x, y) for _, x, y in rows if len(x) == n_common and np.isfinite(y).all()]
    if not use:
        return None
    return use[0][0], np.mean([y for _, y in use], axis=0), len(use)


def source_kind(sample: str) -> str:
    return ("Newly processed from the original instrument records" if NEW_SAMPLE_MARK in sample
            else "Published particle dataset")  # fmt: skip
