"""Apply Gavin's rules to one Bronze sample folder (read through the UC volume FUSE path).

Mirrors data_loader.discover_hierarchy + build_particle_dataframe (particles/regions) and
build_image_pack (positions, quantized FTIR spectra, raw_preds rows, viewer JPEGs) for a single sample,
so new samples land in exactly the shape his dashboard reads. Bronze is only read.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from ..gavin import rules as R

# Bronze sample folder -> (Gavin location, how the location was assigned). Site codes RN0706-NN are the
# lab's RN070626-NN sites (Gavin's sample_aliases.csv maps RN0706-1 <-> RN0607-1 the same way).
NEW_SAMPLE_LOCATIONS = {
    "261009_RN0706-11_Rep1": ("Snake_after_Weiser", "site RN0706-11 == RN070626-11 (Gavin locations_geo, verified)"),
    "261005_RN0706-4_Snake_after_Boise_Owytee_Rep2": ("Snake_after_Boise_and_Owyhee",
                                                      "NEW location; name from Bronze folder text (site RN0706-4), unconfirmed"),
    "261008_RN0706-5_Rep1": ("RN0706-5", "NEW location; site code only, name unknown, unconfirmed"),
}  # fmt: skip
FTIR_RE = re.compile(r"^ftir_(\d+)\.csv$", re.IGNORECASE)
CHANNEL_SPECS = [
    ("fluo", "preview.jpg", 180, 80),
    ("fluo", "fluo.jpg", 1600, 80),
    ("bf", "bf.jpg", 1600, 75),
]
CHANNEL_SOURCES = {"bf": "BF_refl/mosaic_reg{n}.jpg", "fluo": "fluo_refl_HDR/mosaic_reg{n}.jpg"}


class GridRegistry:
    """build_image_pack.GridRegistry seeded from the release grids (ids stay stable)."""

    def __init__(self, grids: pd.DataFrame | None = None):
        self.grids: dict[bytes, int] = {}
        self.arrays: list[np.ndarray] = []
        if grids is not None:
            for _, r in grids.sort_values("grid_id").iterrows():
                wn = np.array(r["wavenumber"], dtype=np.float32)
                self.grids[wn.tobytes()] = int(r["grid_id"])
                while len(self.arrays) <= int(r["grid_id"]):
                    self.arrays.append(None)
                self.arrays[int(r["grid_id"])] = wn

    def grid_id(self, wn: np.ndarray) -> int:
        gid = self.grids.get(wn.tobytes())
        if gid is None:
            gid = len(self.arrays)
            self.grids[wn.tobytes()] = gid
            self.arrays.append(wn)
        return gid

    def frame(self) -> pd.DataFrame:
        return pd.DataFrame({"grid_id": range(len(self.arrays)), "wavenumber": list(self.arrays)})


@dataclass
class SampleResult:
    location: str
    sample: str
    location_basis: str
    particles: pd.DataFrame
    regions: pd.DataFrame
    positions: pd.DataFrame
    raw_preds: pd.DataFrame
    ftir: pd.DataFrame
    images: list[tuple[str, bytes]] = field(
        default_factory=list
    )  # (relative preview path, jpeg bytes)
    lineage: list[dict] = field(default_factory=list)  # Bronze inputs used, with sha256
    log: list[str] = field(default_factory=list)
    prediction_tier: str = ""
    prior_shift_verified: bool = False


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _jpeg(src: Path, max_dim: int, quality: int) -> bytes:
    from PIL import Image

    img = Image.open(src)
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    img.thumbnail((max_dim, max_dim), Image.LANCZOS)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def process_sample(
    sample_dir: Path, grids: GridRegistry, bronze_root: Path, *, images: bool = True
) -> SampleResult:
    sample = sample_dir.name
    location, basis = NEW_SAMPLE_LOCATIONS.get(
        sample, (sample, "UNMAPPED: sample folder used as location")
    )
    log: list[str] = []
    lineage: list[dict] = []

    def use(p: Path, role: str):
        lineage.append({"bronze_path": str(p.relative_to(bronze_root)), "role": role, "sha256": _sha(p),
                        "size_bytes": p.stat().st_size})  # fmt: skip

    preds_dir = sample_dir / "preds"
    sample_files = [p.name for p in sample_dir.iterdir() if p.is_file()]
    preds_files = [p.name for p in preds_dir.iterdir() if p.is_file()] if preds_dir.is_dir() else []
    pred_name, tier = R.select_prediction_name(sample_files, preds_files)
    if pred_name is None:
        raise ValueError(f"{sample}: no approved prediction CSV found")
    pred_path = sample_dir / pred_name
    use(pred_path, "predictions")
    desc_path = pred_path.parent / "prediction_descriptions.yaml"
    descriptions = None
    if desc_path.exists():
        use(desc_path, "prediction_descriptions")
        try:
            import yaml

            descriptions = yaml.safe_load(desc_path.read_text(encoding="utf-8"))
        except ImportError:
            descriptions = None
    shift_ok = R.prediction_shift_verified(pred_name, descriptions)
    raw = pd.read_csv(pred_path, low_memory=False)
    classified = R.classify_polymers(raw)

    region_dirs = sorted((d for d in sample_dir.iterdir() if d.is_dir() and R.REGION_DIR_RE.search(d.name)),
                         key=lambda d: int(R.REGION_DIR_RE.search(d.name).group(1)))  # fmt: skip
    shape_frames, refined, pos_rows, ftir_rows, imgs = [], set(), [], [], []
    for rd in region_dirs:
        n = int(R.REGION_DIR_RE.search(rd.name).group(1))
        files = [p.name for p in rd.iterdir() if p.is_file()]
        coco_name = R.find_region_coco_name(files)
        yml = rd / "BF_refl.yaml"
        if yml.exists():
            use(yml, "calibration")
        px = R.read_pixel_calibration(yml.read_text() if yml.exists() else None)
        if coco_name:
            if "_unet_refined_mask_coco.json" in coco_name:
                refined.add(n)
            coco_path = rd / coco_name
            use(coco_path, "geometry")
            coco = json.loads(coco_path.read_text())
            frame, amb = R.region_shape_metrics(coco, n, px)
            if amb:
                log.append(
                    f"NOTE {sample}/{rd.name}: {amb} particle(s) span multiple FPA tiles -- excluded"
                )
            shape_frames.append(frame)
            # build_image_pack._positions_rows
            meta = (coco.get("images") or [{}])[0]
            w, h = meta.get("width"), meta.get("height")
            if coco.get("annotations") and w and h:
                kept, _ = R.dedup_tile_boundary_annotations(coco["annotations"])
                for a in kept:
                    b = a.get("bbox")
                    if a.get("id") is None or not b or len(b) != 4:
                        raise ValueError(f"COCO position requires id and bbox: {coco_path}")
                    pos_rows.append({"location": location, "sample": sample, "region": n, "particle_id": int(a["id"]),
                                     "cx": float(b[0]) + float(b[2]) / 2, "cy": float(b[1]) + float(b[3]) / 2,
                                     "coco_w": int(w), "coco_h": int(h)})  # fmt: skip
        # build_image_pack._ftir_rows (region-root ftir_<n>.csv only, as the original glob)
        for f in sorted(rd.glob("ftir_*.csv")):
            m = FTIR_RE.match(f.name)
            if not m:
                continue
            try:
                df = pd.read_csv(f).apply(pd.to_numeric, errors="coerce").dropna()
                if df.shape[1] < 2 or len(df) < 8:
                    continue
                wn = df.iloc[:, 0].to_numpy(dtype=np.float32)
                ab = df.iloc[:, 1].to_numpy(dtype=np.float64)
                lo, hi = float(ab.min()), float(ab.max())
                scale = (hi - lo) / 65535.0 or 1.0
                ftir_rows.append({"sample": sample, "region": n, "particle_id": int(m.group(1)),
                                  "grid_id": grids.grid_id(wn), "offset": np.float32(lo), "scale": np.float32(scale),
                                  "y": np.round((ab - lo) / scale).astype(np.uint16)})  # fmt: skip
            except Exception as e:  # noqa: BLE001 - original counts unreadable spectra
                log.append(f"WARN {sample}/{rd.name}/{f.name}: unreadable ({e})")
        if images:
            for channel, name, dim, q in CHANNEL_SPECS:
                src = rd / CHANNEL_SOURCES[channel].format(n=n)
                if src.exists():
                    imgs.append(
                        (f"previews/{location}/{sample}/{rd.name}/{name}", _jpeg(src, dim, q))
                    )
                else:
                    log.append(f"{sample}/{rd.name}: no {channel} image")
    shape_all = (pd.concat(shape_frames, ignore_index=True) if shape_frames
                 else pd.DataFrame({c: pd.Series(dtype="float64") for c in R.SHAPE_COLS}))  # fmt: skip
    if len(shape_all):
        shape_all["region"] = shape_all["region"].astype("int64")
        shape_all["particle_id"] = shape_all["particle_id"].astype("int64")
    particles = R.merge_sample(location, sample, classified, shape_all, refined, len(region_dirs),
                               (sample_dir / ".unet_refinement_complete").exists())  # fmt: skip
    particles["region"] = particles["region"].astype("int64")
    particles["particle_id"] = particles["particle_id"].astype("int64")
    raw_out = raw.copy()
    raw_out.insert(0, "location", location)
    raw_out.insert(1, "sample", sample)
    return SampleResult(
        location=location, sample=sample, location_basis=basis, particles=particles,
        regions=pd.DataFrame({"location": location, "sample": sample,
                              "region": [int(R.REGION_DIR_RE.search(d.name).group(1)) for d in region_dirs]}),
        positions=pd.DataFrame(pos_rows, columns=["location", "sample", "region", "particle_id", "cx", "cy", "coco_w", "coco_h"]),
        raw_preds=raw_out,
        ftir=pd.DataFrame(ftir_rows, columns=["sample", "region", "particle_id", "grid_id", "offset", "scale", "y"]),
        images=imgs, lineage=lineage, log=log, prediction_tier=tier, prior_shift_verified=shift_ok,
    )  # fmt: skip
