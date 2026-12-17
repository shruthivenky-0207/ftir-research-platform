"""Similarity index over every particle spectrum in the particle analysis dataset (read-only, local).

Built once per dataset build and index configuration, then cached under <workspace>/cache. Only spectra that
belong to a particle record are indexed; spectra that are not finite after decoding are counted and skipped.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from ftir_platform.identification.similarity_index import (
    INDEX_VERSION,
    IndexConfig,
    SimilarityIndex,
    to_common,
)

from . import particle_loader as P

META_COLS = ["location", "sample", "region", "particle_id", "polymer", "polymer_confidence", "spectral_quality",
             "failed", "is_plastic"]  # fmt: skip


def _cache_dir() -> Path:
    from components.workspace_store import workspace_dir

    d = workspace_dir() / "cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _build_tag(cfg: IndexConfig) -> str:
    return f"{P.provenance()['gold_run']}_{cfg.config_id}"


def build(cfg: IndexConfig) -> tuple[SimilarityIndex, pd.DataFrame, dict]:
    """Decode every particle spectrum, resample to the common grid, return (index, meta, stats)."""
    grids = P._grids()
    parts = P.particles()[META_COLS]
    loc_files = sorted(
        p for p in (P.data_dir() / "ftir").glob("*.parquet") if p.name != "grids.parquet"
    )
    blocks, metas = [], []
    stats = {"spectra_in_packs": 0, "without_particle_record": 0, "non_finite": 0}
    for f in loc_files:
        pack = P._strings(pd.read_parquet(f))
        stats["spectra_in_packs"] += len(pack)
        pack.insert(0, "location", f.stem)
        m = pack.merge(parts, on=["location", "sample", "region", "particle_id"], how="inner")
        stats["without_particle_record"] += len(pack) - len(m)
        for gid, g in m.groupby("grid_id"):
            Y = np.stack(g["y"].to_numpy()).astype(np.float64)
            Y = Y * g["scale"].to_numpy(float)[:, None] + g["offset"].to_numpy(float)[:, None]
            Z = to_common(Y, grids[int(gid)], cfg)
            ok = np.isfinite(Z).all(axis=1)
            stats["non_finite"] += int((~ok).sum())
            blocks.append(Z[ok].astype(np.float32))
            metas.append(g.loc[ok, META_COLS])
    X = np.concatenate(blocks)
    meta = pd.concat(metas, ignore_index=True)
    stats["indexed"] = len(meta)
    return SimilarityIndex.build(X, cfg), meta, stats


def load_or_build(cfg: IndexConfig | None = None) -> tuple[SimilarityIndex, pd.DataFrame, dict]:
    cfg = cfg or IndexConfig()
    tag = _build_tag(cfg)
    d = _cache_dir()
    fx, fm, fs = d / f"sim_{tag}.npy", d / f"sim_{tag}.parquet", d / f"sim_{tag}.json"
    if fx.exists() and fm.exists() and fs.exists():
        X = np.load(fx, mmap_mode="r")
        stats = json.loads(fs.read_text())
        idx = SimilarityIndex(
            cfg, X, np.asarray(stats.pop("_norm")), np.asarray(stats.pop("_cnorm"))
        )
        return idx, P._strings(pd.read_parquet(fm)), stats
    idx, meta, stats = build(cfg)
    np.save(fx, idx.X)
    meta.to_parquet(fm, index=False)
    fs.write_text(json.dumps({**stats, "index_version": INDEX_VERSION, "config_id": cfg.config_id,
                              "_norm": idx.norm.tolist(), "_cnorm": idx.cnorm.tolist()}))  # fmt: skip
    return idx, meta, {**stats, "index_version": INDEX_VERSION, "config_id": cfg.config_id}


def query_from_particle(
    meta: pd.DataFrame, idx: SimilarityIndex, location, sample, region, particle_id
):
    """Row number and vector of an indexed particle (None if the particle is not indexed)."""
    hit = meta.index[(meta["location"] == location) & (meta["sample"] == sample) & (meta["region"] == int(region))
                     & (meta["particle_id"] == int(particle_id))]  # fmt: skip
    if not len(hit):
        return None, None
    return int(hit[0]), np.asarray(idx.X[int(hit[0])], dtype=np.float64)


def query_from_spectrum(x: np.ndarray, y: np.ndarray, cfg: IndexConfig) -> np.ndarray | None:
    """Any spectrum (wavenumber, absorbance) resampled onto the index grid; None if it does not cover it."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 50:
        return None
    ax = cfg.axis()
    if x[ok].min() > ax[0] or x[ok].max() < ax[-1]:
        return None
    z = to_common(y[ok][None, :], x[ok], cfg)[0]
    return z if np.isfinite(z).all() else None
