"""Assemble Gold from Gavin's released dataset + new Bronze samples (both under Gavin's exact rules).

Release rows are carried verbatim (parity with his dashboard proven in scripts/gavin_parity.py); new
samples are appended. Default-view aggregates reproduce what his pages show with the sidebar defaults.
write_bundle() emits his data/ folder layout so his unmodified pages render Gold.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from ..gavin import GAVIN_COMMIT, RULES_VERSION
from ..gavin import rules as R
from .gavin_bronze import SampleResult

KEYS = ["location", "sample", "region", "particle_id"]


def load_release(data_dir: Path) -> dict:
    ms, cache, ftir = data_dir / "master_sheets", data_dir / ".cache", data_dir / "ftir"

    def csv(name):
        p = ms / name
        return pd.read_csv(p, dtype=str) if p.exists() else pd.DataFrame()

    return {
        "particles": pd.read_parquet(cache / "particles.parquet"),
        "samples": pd.read_parquet(cache / "samples.parquet"),
        "region_registry": pd.read_parquet(cache / "region_registry.parquet"),
        "positions": pd.read_parquet(ms / "positions.parquet"),
        "raw_preds": pd.read_parquet(ms / "raw_preds.parquet"),
        "grids": pd.read_parquet(ftir / "grids.parquet"),
        "ftir": {
            p.stem: pd.read_parquet(p) for p in sorted(ftir.glob("*.parquet")) if p.stem != "grids"
        },
        "locations_geo": csv("locations_geo.csv"),
        "morphology_only": csv("morphology_only_samples.csv"),
        "partial": csv("partial_prediction_samples.csv"),
        "load_log": json.loads((cache / "load_log.json").read_text())
        if (cache / "load_log.json").exists()
        else [],
    }


def _pairs(df: pd.DataFrame) -> set:
    return set(zip(df["location"], df["sample"], strict=True)) if len(df) else set()


def assemble(release: dict, new: list[SampleResult]) -> dict:
    rel_p = release["particles"].copy()
    rel_p["dataset"] = f"gavin_release@{GAVIN_COMMIT[:7]}"
    new_frames = []
    for s in new:
        p = s.particles.copy()
        p["dataset"] = "bronze_new"
        new_frames.append(p)
    clash = _pairs(rel_p) & set().union(*[_pairs(f) for f in new_frames]) if new_frames else set()
    if clash:
        raise ValueError(f"new samples collide with released samples: {sorted(clash)}")
    particles = pd.concat([rel_p, *new_frames], ignore_index=True)
    for c in ("failed", "signal_dropped", "quality_available", "refinement_complete"):
        particles[c] = particles[c].astype(bool)
    particles["is_plastic"] = particles["is_plastic"].astype("boolean")
    particles["polymer"] = (
        particles["polymer"].astype("str").where(particles["polymer"].notna(), None)
    )
    regions = pd.concat([release["region_registry"], *[s.regions for s in new]], ignore_index=True)
    samples = R.build_sample_summary(particles.drop(columns="dataset"))
    # release summary must be unchanged by the union (sample-local computation)
    chk = samples.merge(release["samples"], on=["location", "sample"], suffixes=("", "_rel"))
    bad = [c for c in release["samples"].columns if c not in ("location", "sample")
           and not chk[c].astype(str).equals(chk[f"{c}_rel"].astype(str))]  # fmt: skip
    if bad:
        raise ValueError(f"release sample summary changed after union: {bad}")
    positions = pd.concat([release["positions"], *[s.positions for s in new]], ignore_index=True)
    raw_preds = pd.concat(
        [release["raw_preds"], *[s.raw_preds for s in new]], ignore_index=True, sort=False
    )
    return {"particles": particles, "region_registry": regions, "samples": samples, "positions": positions,
            "raw_preds": raw_preds}  # fmt: skip


def default_views(g: dict, release: dict) -> dict:
    """What Gavin's pages display with the sidebar defaults (all locations/samples selected)."""
    scope = g["particles"].drop(columns="dataset")
    image_only_pairs = (
        _pairs(release["morphology_only"]) if len(release["morphology_only"]) else set()
    )
    partial_pairs = _pairs(release["partial"]) if len(release["partial"]) else set()
    image_only = pd.Series([pr in image_only_pairs for pr in zip(scope.location, scope["sample"], strict=True)],
                           index=scope.index)  # fmt: skip
    filtered = scope[R.default_filter_mask(scope, image_only)]
    per_sample, per_loc = R.plastics_per_location(scope, filtered, image_only_pairs | partial_pairs)
    comp = R.polymer_composition(filtered, per_sample)
    morph = filtered[filtered["aspect_ratio"].notna() & filtered["circularity"].notna()].copy()
    morph["shape_class"] = R.shape_class(morph["aspect_ratio"], morph["circularity"])
    shape = morph.groupby(["location", "shape_class"]).size().reset_index(name="n")
    shape["pct"] = shape["n"] / shape.groupby("location")["n"].transform("sum") * 100
    summ = R.build_sample_summary(scope)
    rerun = R.rerun_flags(
        summ[[pr not in image_only_pairs for pr in zip(summ.location, summ["sample"], strict=True)]]
    )
    return {"filtered_mask": R.default_filter_mask(scope, image_only), "location_plastics": per_loc,
            "sample_plastics": per_sample, "polymer_composition": comp, "shape_breakdown": shape,
            "rerun_candidates": rerun}  # fmt: skip


def locations_table(release: dict, new: list[SampleResult]) -> pd.DataFrame:
    geo = release["locations_geo"].copy()
    geo["source"] = "gavin_locations_geo"
    geo["location_basis"] = None
    rows = []
    for s in new:
        if s.location in set(geo["location"]):
            geo.loc[geo["location"] == s.location, "location_basis"] = s.location_basis
        else:
            rows.append({"location": s.location, "lat": None, "lon": None, "confidence": "none", "country": None,
                         "note": "no coordinates (new location from Bronze)", "source": "bronze_new",
                         "location_basis": s.location_basis})  # fmt: skip
    return pd.concat([geo, pd.DataFrame(rows)], ignore_index=True).drop_duplicates("location")


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _manifest(target: Path, built_by: str, **extra) -> None:
    """provenance.py MANIFEST.json shape so his validate_data.py can read it."""
    rec = {"artifact": target.name, "built_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S"),
           "built_by": built_by, "git_commit": GAVIN_COMMIT[:7], "sha256": _sha256(target),
           "size_bytes": target.stat().st_size, **extra}  # fmt: skip
    target.with_name(target.name + ".MANIFEST.json").write_text(
        json.dumps(rec, indent=2, default=str)
    )


def write_bundle(out: Path, release_data_dir: Path, release: dict, g: dict, new: list[SampleResult],
                 grids_frame: pd.DataFrame, run_id: str) -> dict:  # fmt: skip
    """Gavin's data/ layout under out/data, rebuilt from Gold frames; release assets copied unchanged."""
    data = out / "data"
    if data.exists():
        shutil.rmtree(data)
    shutil.copytree(
        release_data_dir, data
    )  # previews/, embeddings/, master_sheets/, ftir/ as released
    cache, ms, ftir = data / ".cache", data / "master_sheets", data / "ftir"
    p = g["particles"].drop(columns="dataset")
    p.to_parquet(cache / "particles.parquet")
    g["samples"].to_parquet(cache / "samples.parquet")
    g["region_registry"].to_parquet(cache / "region_registry.parquet")
    log = list(release["load_log"]) + [line for s in new for line in s.log] + [
        f"GOLD {run_id}: {len(new)} Bronze sample(s) added with {RULES_VERSION}"]  # fmt: skip
    (cache / "load_log.json").write_text(json.dumps(log))
    (cache / "fingerprint.txt").write_text(f"gold:{run_id}")
    for name in ("particles.parquet", "samples.parquet", "region_registry.parquet"):
        _manifest(cache / name, f"ftir_platform.gold_v2 ({RULES_VERSION})", rows=int(len(pd.read_parquet(cache / name))),
                  gold_run_id=run_id, source_variant="gavin_release+bronze_new")  # fmt: skip
    g["positions"].to_parquet(ms / "positions.parquet", index=False)
    g["raw_preds"].to_parquet(ms / "raw_preds.parquet", index=False)
    for name in ("positions.parquet", "raw_preds.parquet"):
        _manifest(ms / name, f"ftir_platform.gold_v2 ({RULES_VERSION})", gold_run_id=run_id)
    by_loc: dict[str, list[pd.DataFrame]] = {}
    for s in new:
        by_loc.setdefault(s.location, []).append(s.ftir)
    for loc, frames in by_loc.items():
        path = ftir / f"{loc}.parquet"
        old = pd.read_parquet(path) if path.exists() else None
        pd.concat([f for f in [old, *frames] if f is not None], ignore_index=True).to_parquet(
            path, index=False
        )
    grids_frame.to_parquet(ftir / "grids.parquet", index=False)
    n_img = 0
    for s in new:
        for rel, blob in s.images:
            dest = data / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(blob)
            n_img += 1
    files = [f for f in data.rglob("*") if f.is_file()]
    return {"files": len(files), "bytes": sum(f.stat().st_size for f in files), "new_images": n_img}
