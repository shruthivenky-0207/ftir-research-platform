"""Gavin's dashboard rules, ported verbatim in behaviour (pinned commit, see package docstring).

Each function names the original it mirrors (file::function at commit 310f7e8). File discovery is
replaced by pure functions over file NAMES and parsed contents, so the same rules run on Bronze objects
inside Databricks. Nothing here changes a source value.
"""

from __future__ import annotations

import re
from datetime import date as date_type
from datetime import datetime

import numpy as np
import pandas as pd

# ------------------------------------------------------------------ config.py constants (verbatim)
POLYMER_CLASSES = [
    "Acrylonitrile Styrene Polymers", "Ethylene-vinyl acetate", "Nylon", "Polycarbonate", "Polyethylene",
    "Polyethylene/butylene terephthalate", "Polymethyl methacrylate", "Polypropylene", "Polystyrene",
    "Polyurethane", "Polyvinyl chloride",
]  # fmt: skip
NON_PLASTIC_CLASSES = [
    "Cellulose",
    "Cellulose acetate",
    "Digested Tissue",
    "Protein",
    "Sand",
    "insect fragments",
]
EXTRA_PLASTIC_CLASSES = ["Polylactic acid"]
POLYMER_ABBR = {
    "Acrylonitrile Styrene Polymers": "ABS/SAN", "Ethylene-vinyl acetate": "EVA", "Nylon": "Nylon",
    "Polycarbonate": "PC", "Polyethylene": "PE", "Polyethylene/butylene terephthalate": "PET/PBT",
    "Polymethyl methacrylate": "PMMA", "Polypropylene": "PP", "Polystyrene": "PS", "Polyurethane": "PU",
    "Polyvinyl chloride": "PVC", "Polylactic acid": "PLA",
}  # fmt: skip
NON_PLASTIC_LABEL = "Non-plastic/Other"
UNCLASSIFIED_LABEL = "Unclassified (failed)"
POLYMER_COLORS = {
    "ABS/SAN": "#2a78d6", "EVA": "#1baf7a", "Nylon": "#eda100", "PC": "#008300", "PE": "#4a3aa7",
    "PET/PBT": "#e34948", "PMMA": "#e87ba4", "PP": "#eb6834", "PS": "#a8532e", "PU": "#009c90",
    "PVC": "#c94f7c", "PLA": "#6b6b0f", NON_PLASTIC_LABEL: "#8a8a86", UNCLASSIFIED_LABEL: "#c3c2b7",
}  # fmt: skip
FALLBACK_UM_PER_PX_X = 1277.48 / 610
FALLBACK_UM_PER_PX_Y = 940.44 / 450
DEFAULT_QUALITY_THRESHOLD = 0.5  # min "interpretable" probability to keep a spectrum
DEFAULT_CONFIDENCE_THRESHOLD = 0.5  # filters.py sidebar default
FIBER_ASPECT_RATIO_THRESHOLD = 3.0
DEFAULT_SAMPLE_MASS_KG = 0.1
COSTA_RICA_UNIT_G = 907.185
COSTA_RICA_SAMPLE_UNITS_OVERRIDE = {"260724_CR_Combined-L7B": 3.5, "260725_CR_Combined-L1B": 4.0,
                                    "260726_CR_Combined-L4B": 4.0}  # fmt: skip
COSTA_RICA_LOCATIONS = {"L1", "L4", "L7"}
OIL_SEPARATED_SAMPLE_RE = re.compile(r"^\d{6}_RN")
REGION_DIR_RE = re.compile(r"_reg(\d+)$", re.IGNORECASE)
SAMPLE_DATE_RE = re.compile(r"^(\d{6})_(.+)$")
MASK_COCO_RE = re.compile(r"^mos_reg\d+_mask_coco\.json$", re.IGNORECASE)
# pages/3_Data_Quality.py re-run thresholds
LOW_PARTICLES, LOW_SCORED_PCT, LOW_INTERPRETABLE_PCT = 20, 20.0, 50.0

NON_POLYMER_COLS = {"location", "sample", "region", "run", "failed", "signal_dropped"}
QUALITY_COLS = {"interpretable", "noisy"}


# ------------------------------------------------------------------ config.py helpers
def sample_mass_kg(location: str, sample: str) -> float:
    """config.py::sample_mass_kg"""
    if location in COSTA_RICA_LOCATIONS:
        return COSTA_RICA_SAMPLE_UNITS_OVERRIDE.get(sample, 1.0) * COSTA_RICA_UNIT_G / 1000.0
    return DEFAULT_SAMPLE_MASS_KG


def is_oil_separated(sample: str) -> bool:
    """config.py::is_oil_separated"""
    return bool(OIL_SEPARATED_SAMPLE_RE.match(sample))


# ------------------------------------------------------------------ data_loader.py
def parse_sample_name(sample_dir_name: str) -> tuple[date_type | None, int]:
    """data_loader.py::parse_sample_name"""
    m = SAMPLE_DATE_RE.match(sample_dir_name)
    date_str, rest = (m.group(1), m.group(2)) if m else (None, sample_dir_name)
    sample_date = None
    if date_str:
        try:
            sample_date = datetime.strptime(date_str, "%y%m%d").date()
        except ValueError:
            sample_date = None
    rep_match = re.search(r"(\d+)$", rest)
    return sample_date, int(rep_match.group(1)) if rep_match else 1


def select_prediction_name(
    sample_files: list[str], preds_files: list[str]
) -> tuple[str | None, str]:
    """data_loader.py::select_prediction_file over file NAMES.

    sample_files: names directly in the sample folder; preds_files: names in sample/preds/.
    Returns (relative name or None, tier). Raises ValueError when a tier is ambiguous.
    """
    tiers = [
        (
            "preds_current(preds/)",
            [f"preds/{n}" for n in preds_files if n.endswith("_preds_current.csv")],
        ),
        ("preds_current", [n for n in sample_files if n.endswith("_preds_current.csv")]),
        (
            "preds+shift+bkgd_sub",
            [n for n in sample_files if re.fullmatch(r".*_preds\+shift\+bkgd_sub.*\.csv", n)],
        ),
        ("preds", [n for n in sample_files if n.endswith("_preds.csv")]),
    ]
    for tier, cands in tiers:
        if len(cands) > 1:
            raise ValueError(f"Ambiguous prediction files: {len(cands)} candidates in tier {tier}")
        if cands:
            return cands[0], tier
    return None, "none"


def prediction_shift_verified(pred_name: str, descriptions: dict | None) -> bool:
    """data_loader.py::prediction_shift_verified (descriptions = parsed prediction_descriptions.yaml)."""
    base = pred_name.rsplit("/", 1)[-1]
    if not base.endswith("_preds_current.csv") or not descriptions:
        return False
    return (descriptions.get(base) or {}).get("prior_shift") is True


def _abbr_for(raw_col: str) -> str:
    if raw_col in POLYMER_ABBR:
        return POLYMER_ABBR[raw_col]
    if raw_col in NON_PLASTIC_CLASSES:
        return NON_PLASTIC_LABEL
    return raw_col


def classify_polymers(raw: pd.DataFrame) -> pd.DataFrame:
    """data_loader.py::classify_polymers (probability columns discovered per file)."""
    df = raw.copy()
    df = df.rename(columns={"run": "particle_id"})
    meta_cols = NON_POLYMER_COLS - {"run"} | {"particle_id"}
    prob_cols = [c for c in df.columns if c not in meta_cols and c not in QUALITY_COLS]
    probs = df[prob_cols].apply(pd.to_numeric, errors="coerce")
    has_any = probs.notna().any(axis=1)
    winner = pd.Series(np.nan, index=df.index, dtype=object)
    if has_any.any():
        winner.loc[has_any] = probs.loc[has_any].idxmax(axis=1)
    df["polymer"] = winner.map(lambda c: _abbr_for(c) if isinstance(c, str) else np.nan)
    df["polymer_confidence"] = probs.max(axis=1).where(has_any, other=np.nan)
    df["is_plastic"] = (
        df["polymer"]
        .map(lambda p: pd.NA if pd.isna(p) else p != NON_PLASTIC_LABEL)
        .astype("boolean")
    )
    if "interpretable" in df.columns:
        df["spectral_quality"] = pd.to_numeric(df["interpretable"], errors="coerce")
    else:
        df["spectral_quality"] = np.nan
    df["quality_available"] = df["spectral_quality"].notna()
    failed = (
        df["failed"].astype(bool) if "failed" in df.columns else pd.Series(False, index=df.index)
    )
    if "signal_dropped" in df.columns:
        dropped = df["signal_dropped"].fillna(False).astype(bool)
    else:
        dropped = pd.Series(False, index=df.index)
    df["signal_dropped"] = dropped
    df["failed"] = failed | dropped
    keep = ["region", "particle_id", "failed", "signal_dropped", "polymer", "polymer_confidence", "is_plastic",
            "spectral_quality", "quality_available"]  # fmt: skip
    return df[keep]


def read_pixel_calibration(yaml_text: str | None) -> tuple[float, float]:
    """data_loader.py::_read_pixel_calibration (yaml.safe_load when available; same fallback on error)."""
    try:
        try:
            import yaml

            data = yaml.safe_load(yaml_text)
            opt = data[0]["optical_imaging"]
        except ImportError:  # strict reader for the flat BF_refl.yaml layout (no PyYAML locally)
            opt = _flat_yaml_section(yaml_text, "optical_imaging")
        return float(opt["img_dx"]) / float(opt["img_px"]), float(opt["img_dy"]) / float(
            opt["img_py"]
        )
    except Exception:  # noqa: BLE001 - mirrors the original broad fallback
        return FALLBACK_UM_PER_PX_X, FALLBACK_UM_PER_PX_Y


def _flat_yaml_section(text: str, section: str) -> dict:
    out, inside, indent = {}, False, None
    for line in text.splitlines():
        if not line.strip():
            continue
        lead = len(line) - len(line.lstrip(" -"))
        key, _, val = line.strip(" -").partition(":")
        if key == section and not val.strip():
            inside, indent = True, lead
            continue
        if inside:
            if lead <= indent:
                break
            out[key.strip()] = val.strip()
    if not out:
        raise ValueError(f"section {section} not found")
    return out


def find_region_coco_name(region_files: list[str]) -> str | None:
    """data_loader.py::find_region_coco_json over region file NAMES."""
    refined = sorted(
        n for n in region_files if re.fullmatch(r"mosaic_reg.*_unet_refined_mask_coco\.json", n)
    )
    if refined:
        return refined[0]
    matches = [n for n in region_files if MASK_COCO_RE.match(n)]
    if matches:
        return matches[0]
    return "coco_annotations.json" if "coco_annotations.json" in region_files else None


def dedup_tile_boundary_annotations(annotations: list[dict]) -> tuple[list[dict], int]:
    """data_loader.py::dedup_tile_boundary_annotations -> (kept, n_ambiguous_ids)."""
    by_id: dict[int, list[dict]] = {}
    for a in annotations:
        pid = a.get("id")
        if pid is None:
            continue
        by_id.setdefault(pid, []).append(a)
    result, ambiguous = [], 0
    for group in by_id.values():
        if len(group) > 1 and len({a.get("area") for a in group}) > 1:
            ambiguous += 1
            continue
        result.append(group[0])
    return result, ambiguous


def _largest_polygon(segmentation):
    if not segmentation:
        return None
    poly = max(segmentation, key=len)
    pts = np.asarray(poly, dtype=float).reshape(-1, 2)
    return pts if len(pts) >= 2 else None


def _min_area_rect_dims(hull_pts: np.ndarray) -> tuple[float, float]:
    n = len(hull_pts)
    if n < 2:
        return 0.0, 0.0
    if n == 2:
        d = float(np.linalg.norm(hull_pts[1] - hull_pts[0]))
        return d, 0.0
    best_area, best_wh = np.inf, (0.0, 0.0)
    for i in range(n):
        p1, p2 = hull_pts[i], hull_pts[(i + 1) % n]
        edge = p2 - p1
        length = float(np.hypot(edge[0], edge[1]))
        if length < 1e-9:
            continue
        u = edge / length
        v = np.array([-u[1], u[0]])
        proj_u, proj_v = hull_pts @ u, hull_pts @ v
        w, h = proj_u.max() - proj_u.min(), proj_v.max() - proj_v.min()
        if w * h < best_area:
            best_area, best_wh = w * h, (float(w), float(h))
    return max(best_wh), min(best_wh)


def _max_pairwise_distance(pts: np.ndarray) -> float:
    if len(pts) < 2:
        return 0.0
    diff = pts[:, None, :] - pts[None, :, :]
    return float(np.hypot(diff[..., 0], diff[..., 1]).max())


def _polygon_perimeter(pts_um: np.ndarray) -> float:
    if len(pts_um) < 2:
        return 0.0
    closed = pts_um if np.allclose(pts_um[0], pts_um[-1]) else np.vstack([pts_um, pts_um[0]])
    seg = np.diff(closed, axis=0)
    return float(np.hypot(seg[:, 0], seg[:, 1]).sum())


SHAPE_COLS = ["region", "particle_id", "area_um2", "perimeter_um", "major_axis_um", "minor_axis_um",
              "aspect_ratio", "circularity", "feret_max_um"]  # fmt: skip


def region_shape_metrics(
    coco: dict, region_num: int, px: tuple[float, float]
) -> tuple[pd.DataFrame, int]:
    """data_loader.py::load_region_shape_metrics on parsed COCO + calibration -> (frame, n_ambiguous)."""
    from scipy.spatial import ConvexHull, QhullError

    if not isinstance(coco, dict) or not isinstance(coco.get("annotations"), list):
        raise ValueError("COCO annotations must be a list")
    px_x, px_y = px
    px_area = px_x * px_y
    annotations, ambiguous = dedup_tile_boundary_annotations(coco.get("annotations", []))
    rows = []
    for ann in annotations:
        particle_id, area_px = ann.get("id"), ann.get("area")
        if particle_id is None or area_px is None:
            continue
        area_um2 = float(area_px) * px_area
        perimeter_um = major_um = minor_um = aspect_ratio = circularity = feret_max_um = np.nan
        pts = _largest_polygon(ann.get("segmentation"))
        if pts is not None:
            try:
                pts_um = pts * np.array([px_x, px_y])
                perimeter_um = _polygon_perimeter(pts_um)
                hull_pts = pts_um
                if len(pts_um) >= 3:
                    try:
                        hull_pts = pts_um[ConvexHull(pts_um).vertices]
                    except QhullError:
                        pass
                major_um, minor_um = _min_area_rect_dims(hull_pts)
                feret_max_um = _max_pairwise_distance(hull_pts)
                if minor_um > 1e-9:
                    aspect_ratio = major_um / minor_um
                if perimeter_um > 1e-9:
                    circularity = (4 * np.pi * area_um2) / (perimeter_um**2)
            except Exception:  # noqa: BLE001,S110 - original logs a WARN and keeps the row with NaN shape
                pass
        rows.append(dict(region=region_num, particle_id=particle_id, area_um2=area_um2, perimeter_um=perimeter_um,
                         major_axis_um=major_um, minor_axis_um=minor_um, aspect_ratio=aspect_ratio,
                         circularity=circularity, feret_max_um=feret_max_um))  # fmt: skip
    frame = (
        pd.DataFrame(rows)
        if rows
        else pd.DataFrame({c: pd.Series(dtype="float64") for c in SHAPE_COLS})
    )
    return frame, ambiguous


def merge_sample(location, sample, classified: pd.DataFrame | None, shape_all: pd.DataFrame,
                 refined_regions: set[int], n_regions_imaged: int, refinement_complete: bool) -> pd.DataFrame:  # fmt: skip
    """data_loader.py::build_particle_dataframe per-sample body (classification x geometry merge)."""
    if classified is None:  # image-only release
        classified = shape_all[["region", "particle_id"]].copy()
        classified["failed"] = False
        classified["signal_dropped"] = False
        classified["polymer"] = None
        classified["polymer_confidence"] = np.nan
        classified["is_plastic"] = pd.array([pd.NA] * len(classified), dtype="boolean")
        classified["spectral_quality"] = np.nan
        classified["quality_available"] = False
    elif refined_regions:
        ids = shape_all.loc[shape_all["region"].isin(refined_regions), ["region", "particle_id"]]
        non_refined = classified[~classified["region"].isin(refined_regions)]
        refined = classified[classified["region"].isin(refined_regions)].merge(
            ids, how="inner", on=["region", "particle_id"]
        )
        classified = pd.concat([non_refined, refined], ignore_index=True)
    merged = classified.merge(shape_all, how="left", on=["region", "particle_id"])
    sample_date, replicate = parse_sample_name(sample)
    merged.insert(0, "location", location)
    merged.insert(1, "sample", sample)
    merged["sample_date"] = sample_date
    merged["replicate"] = replicate
    merged["refinement_complete"] = refinement_complete
    merged["n_regions_imaged"] = n_regions_imaged
    return merged


def build_sample_summary(particles: pd.DataFrame) -> pd.DataFrame:
    """data_loader.py::build_sample_summary"""
    if particles.empty:
        return pd.DataFrame()
    rows = []
    for (location, sample), g in particles.groupby(["location", "sample"], sort=False):
        classified = g[g["polymer"].notna()]
        top = (
            classified["polymer"].value_counts().head(3).index.tolist()
            if not classified.empty
            else []
        )
        quality_known = g[g["quality_available"]]
        rows.append(dict(
            location=location, sample=sample, sample_date=g["sample_date"].iloc[0], replicate=g["replicate"].iloc[0],
            n_particles=len(g), n_failed=int(g["failed"].sum()), n_regions_imaged=int(g["n_regions_imaged"].iloc[0]),
            n_regions_with_particles=g["region"].nunique(), top_polymers=", ".join(top) if top else "n/a",
            mean_area_um2=float(g["area_um2"].mean()) if g["area_um2"].notna().any() else np.nan,
            median_area_um2=float(g["area_um2"].median()) if g["area_um2"].notna().any() else np.nan,
            pct_quality_scored=float(g["quality_available"].mean() * 100),
            pct_interpretable=(float((quality_known["spectral_quality"] >= DEFAULT_QUALITY_THRESHOLD).mean() * 100)
                               if not quality_known.empty else np.nan),
            refinement_complete=bool(g["refinement_complete"].iloc[0]),
        ))  # fmt: skip
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ filters.py / pages
def default_filter_mask(df: pd.DataFrame, image_only: pd.Series | None = None, *,
                        quality_threshold: float = DEFAULT_QUALITY_THRESHOLD, include_unknown: bool = True,
                        confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD, show_nonplastic: bool = False,
                        include_image_only: bool = True, feret_range: tuple[float, float] | None = None) -> pd.Series:  # fmt: skip
    """filters.py::render_sidebar refinement with the sidebar DEFAULTS (all locations/samples/polymers).

    image_only: the explicit morphology_only_samples registry mask (never inferred). Returns the boolean
    mask selecting filtered_df rows out of the in-scope particles (scope_df).
    """
    image_only = (
        pd.Series(False, index=df.index)
        if image_only is None
        else image_only.reindex(df.index).fillna(False)
    )
    keep = ~df["failed"].fillna(True)
    if not include_image_only:
        keep &= ~image_only
    qp = df["spectral_quality"] >= quality_threshold
    if include_unknown:
        qp = qp | ~df["quality_available"]
    keep &= qp | image_only
    if confidence_threshold > 0:
        keep &= (df["polymer_confidence"] >= confidence_threshold) | image_only
    if feret_range is not None:
        f = df["feret_max_um"]
        keep &= f.between(feret_range[0], feret_range[1]) | f.isna()
    if not show_nonplastic:
        keep &= df["polymer"] != NON_PLASTIC_LABEL
    return keep.fillna(False).astype(bool)


def rerun_flags(summary: pd.DataFrame) -> pd.DataFrame:
    """pages/3_Data_Quality.py re-run candidates."""
    f = summary.copy()
    f["flag_low_particles"] = f["n_particles"] < LOW_PARTICLES
    f["flag_low_quality_coverage"] = f["pct_quality_scored"] < LOW_SCORED_PCT
    f["flag_low_interpretable"] = f["pct_quality_scored"].ge(LOW_SCORED_PCT) & f[
        "pct_interpretable"
    ].lt(LOW_INTERPRETABLE_PCT)
    f["any_flag"] = f[
        ["flag_low_particles", "flag_low_quality_coverage", "flag_low_interpretable"]
    ].any(axis=1)

    def reasons(r):
        out = []
        if r["flag_low_particles"]:
            out.append(f"< {LOW_PARTICLES} particles")
        if r["flag_low_quality_coverage"]:
            out.append(f"< {LOW_SCORED_PCT:.0f}% of particles quality-scored")
        if r["flag_low_interpretable"]:
            out.append(f"< {LOW_INTERPRETABLE_PCT:.0f}% interpretable")
        return "; ".join(out)

    f["rerun_reasons"] = f.apply(reasons, axis=1)
    return f


SHAPE_ORDER = ["Round/compact", "Irregular", "Elongated", "Fiber-like"]


def shape_class(aspect_ratio: pd.Series, circularity: pd.Series) -> pd.Series:
    """pages/1_Compare_Locations.py 'Particle shape breakdown' (only rows with both metrics are classed)."""
    out = np.select([aspect_ratio >= FIBER_ASPECT_RATIO_THRESHOLD, aspect_ratio >= 1.5, circularity < 0.6],
                    ["Fiber-like", "Elongated", "Irregular"], default="Round/compact")  # fmt: skip
    return pd.Series(
        np.where(aspect_ratio.notna() & circularity.notna(), out, None), index=aspect_ratio.index
    )


def plastics_per_location(
    scope: pd.DataFrame, filtered: pd.DataFrame, excluded_pairs: set | None = None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """pages/1_Compare_Locations.py 'Identified plastic particles per location' -> (per_sample, per_location).

    scope: in-scope particles (denominator samples); filtered: default-filtered particles;
    excluded_pairs: image-only + partial-prediction (location, sample) pairs (no mass denominator).
    """
    excluded_pairs = excluded_pairs or set()
    plastics = filtered[filtered["is_plastic"] == True]  # noqa: E712 - nullable boolean, as original
    pairs = scope[["location", "sample"]].drop_duplicates()
    pairs = pairs[
        [
            (lo, sa) not in excluded_pairs
            for lo, sa in zip(pairs.location, pairs["sample"], strict=True)
        ]
    ]
    per_sample = pairs.merge(plastics.groupby(["location", "sample"]).size().rename("n_plastics"),
                             left_on=["location", "sample"], right_index=True, how="left")  # fmt: skip
    per_sample["n_plastics"] = per_sample["n_plastics"].fillna(0).astype(int)
    per_sample["mass_kg"] = [
        sample_mass_kg(lo, sa)
        for lo, sa in zip(per_sample.location, per_sample["sample"], strict=True)
    ]
    agg = (per_sample.groupby("location").agg(n_plastics=("n_plastics", "sum"), mass_kg=("mass_kg", "sum"),
                                              n_samples=("sample", "nunique")).reset_index())  # fmt: skip
    agg["per_kg"] = agg["n_plastics"] / agg["mass_kg"]
    agg["is_water"] = agg["location"].isin(COSTA_RICA_LOCATIONS)
    oil = (
        per_sample.assign(oil=per_sample["sample"].map(is_oil_separated))
        .groupby("location")["oil"]
        .all()
    )
    agg["oil_separated"] = agg["location"].map(oil)
    return per_sample, agg


def polymer_composition(filtered: pd.DataFrame, per_sample: pd.DataFrame) -> pd.DataFrame:
    """pages/1_Compare_Locations.py 'Polymer composition': % of classified particles and plastics per kg."""
    classified = filtered[filtered["polymer"].notna()]
    pct = classified.groupby(["location", "polymer"]).size().reset_index(name="n")
    pct["pct"] = pct["n"] / pct.groupby("location")["n"].transform("sum") * 100
    plastics = filtered[filtered["is_plastic"] == True]  # noqa: E712
    pk = plastics.merge(per_sample[["location", "sample"]], on=["location", "sample"], how="inner")
    pk = pk.groupby(["location", "polymer"]).size().reset_index(name="n_plastic")
    masses = per_sample.groupby("location")["mass_kg"].sum()
    pk["per_kg"] = pk["n_plastic"] / pk["location"].map(masses)
    return pct.merge(pk, on=["location", "polymer"], how="outer")


# ------------------------------------------------------------------ app.py / pages (remaining formulas)
POLYMER_ORDER = [k for k in POLYMER_COLORS if k not in (NON_PLASTIC_LABEL, UNCLASSIFIED_LABEL)] + [
    NON_PLASTIC_LABEL
]


def sort_polymers(labels) -> list:
    """Stable display order: fixed palette order, then any other label alphabetically."""
    rank = {p: i for i, p in enumerate(POLYMER_ORDER)}
    return sorted(set(labels), key=lambda p: (rank.get(p, len(rank)), str(p)))


def likely_microplastic_mask(df: pd.DataFrame) -> pd.Series:
    """app.py overview: interpretable (quality >= 0.5) AND top match > 0.5 AND plastic (unscored excluded)."""
    return ((df["spectral_quality"] >= 0.5) & (df["polymer_confidence"] > 0.5)
            & (df["is_plastic"] == True)).fillna(False).astype(bool)  # noqa: E712  # fmt: skip


def geometric_standard_deviation(vals) -> float | None:
    """viz.py::geometric_standard_deviation"""
    clean = pd.to_numeric(pd.Series(vals), errors="coerce").dropna().astype(float)
    clean = clean[np.isfinite(clean) & (clean > 0)]
    if len(clean) < 2:
        return None
    return float(np.exp(np.log(clean).std(ddof=1)))


def kde_curve(vals: pd.Series, log_scale: bool):
    """viz.py::kde_curve -> (xs, ys) or None (each curve integrates to 1)."""
    from scipy.stats import gaussian_kde

    vals = pd.Series(vals).dropna()
    if log_scale:
        vals = vals[vals > 0]
    if len(vals) < 5 or vals.nunique() < 2:
        return None
    x = np.log10(vals) if log_scale else vals.astype(float)
    kde = gaussian_kde(x)
    grid = np.linspace(x.min(), x.max(), 200)
    return (10**grid if log_scale else grid), kde(grid)


def differences_at_a_glance(
    filtered: pd.DataFrame, scope: pd.DataFrame, locations: list[str]
) -> pd.DataFrame:
    """pages/1_Compare_Locations.py 'Differences at a glance'."""
    rows = []
    for loc in locations:
        g = filtered[filtered["location"] == loc]
        gc = g[g["polymer"].notna()]
        fiber_base = g["aspect_ratio"].notna()
        scored = scope[(scope["location"] == loc) & scope["quality_available"]]
        rows.append({
            "Location": loc, "Median area (µm²)": g["area_um2"].median(),
            "Dominant polymer": gc["polymer"].value_counts().idxmax() if not gc.empty else "n/a",
            "Fiber-like %": ((g.loc[fiber_base, "aspect_ratio"] >= FIBER_ASPECT_RATIO_THRESHOLD).mean() * 100
                             if fiber_base.any() else np.nan),
            "% Noisy spectra": ((scored["spectral_quality"] < DEFAULT_QUALITY_THRESHOLD).mean() * 100
                                if not scored.empty else np.nan),
            "n particles": len(g),
        })  # fmt: skip
    return pd.DataFrame(rows).sort_values("Location") if rows else pd.DataFrame()
