"""Finite allowlist of research tools. The ONLY way the copilot touches data.

Each tool: typed, validated parameters -> bounded Python computation on local files -> Evidence.
No tool executes code, SQL or shell text, opens arbitrary paths, or uses the network.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
from data import local_loader as L
from data.spectral_adapter import SpectralSet
from intelligence import calculation_engine as E
from intelligence.evidence_builder import Evidence, from_metric, safe_text
from intelligence.metric_registry import DEFINITIONS, Scope, compute, explain
from intelligence.report_search import default_index
from intelligence.sample_registry import SampleRecord
from intelligence.scientific_context import AnalysisContext

from ftir_platform.gold.configuration import GOLD_VERSION, QCConfig
from ftir_platform.identification.reference_library import production_library

TILE_ID = re.compile(r"^[0-9a-f]{64}$")
DECISIONS_DOC = "reports/phase4_lab_decision_package.md"


class ToolError(ValueError):
    """Invalid input or missing context; carries a user-facing message."""


@dataclass
class ToolContext:
    ctx: AnalysisContext
    upload_set: SpectralSet | None = None
    upload_record: SampleRecord | None = None


@dataclass(frozen=True)
class Param:
    kind: type
    required: bool = False
    choices: tuple = ()
    lo: float | None = None
    hi: float | None = None


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    params: dict[str, Param]
    fn: Callable = field(repr=False)


def validate(tool: Tool, args: dict) -> dict:
    unknown = set(args) - set(tool.params)
    if unknown:
        raise ToolError(f"{tool.name}: unknown argument(s) {sorted(unknown)}")
    out = {}
    for name, p in tool.params.items():
        v = args.get(name)
        if v is None:
            if p.required:
                raise ToolError(f"{tool.name}: '{name}' is required")
            continue
        if p.kind is int:
            if isinstance(v, bool) or not isinstance(v, int | np.integer):
                raise ToolError(f"{tool.name}: '{name}' must be an integer")
            v = int(v)
        elif p.kind is float:
            if isinstance(v, bool) or not isinstance(v, int | float | np.number):
                raise ToolError(f"{tool.name}: '{name}' must be a number")
            v = float(v)
        elif p.kind is str:
            if not isinstance(v, str) or len(v) > 200:
                raise ToolError(f"{tool.name}: '{name}' must be a short text value")
        if p.choices and v not in p.choices:
            raise ToolError(f"{tool.name}: '{name}' must be one of {list(p.choices)}")
        if p.lo is not None and v < p.lo or p.hi is not None and v > p.hi:
            raise ToolError(f"{tool.name}: '{name}' out of range [{p.lo}, {p.hi}]")
        if name == "tile_id" and not (TILE_ID.match(v) or v.startswith("upload:")):
            raise ToolError(f"{tool.name}: tile_id must be a 64-character file fingerprint")
        out[name] = v
    return out


# ---------------------------------------------------------------------------- shared helpers
def _sample(tc: ToolContext, key: str | None) -> SampleRecord:
    if (
        tc.ctx.dataset == "upload"
        and tc.upload_record is not None
        and key in (None, tc.upload_record.sample_id)
    ):
        return tc.upload_record
    key = key or tc.ctx.sample_key
    if not key:
        raise ToolError(
            "No sample is selected. Choose one in the left panel, or name a sample id such as 261008."
        )
    hits = E.registry().resolve(key)
    if not hits:
        raise ToolError(
            f"No sample matches “{safe_text(key, 40)}” exactly. Try the Sample search on the Sample intelligence page."
        )
    if len(hits) > 1:
        raise ToolError(
            "That identifier matches several samples: "
            + ", ".join(h.folder for h in hits)
            + ". Please use the full folder name."
        )
    return hits[0]


def _set(tc: ToolContext, tile_id: str | None = None) -> tuple[SpectralSet, str]:
    if tc.ctx.dataset == "upload":
        if tc.upload_set is None:
            raise ToolError("No uploaded file is loaded in this session.")
        return tc.upload_set, tc.upload_record.sample_id if tc.upload_record else "upload"
    tid = tile_id or tc.ctx.tile_id
    if not tid:
        raise ToolError("No tile is selected. Choose a camera tile in the left panel.")
    try:
        return E.tile_set(tid, "absorbance"), tid
    except KeyError as e:
        raise ToolError(
            "That tile is not in the local 36-tile slice, so its spectra are not on this computer."
        ) from e


def _scope_for(tc: ToolContext, tid: str, s: SpectralSet, what: str = "tile") -> Scope:
    if tc.ctx.dataset == "upload":
        kind = "SYNTHETIC" if s.is_synthetic else "UPLOAD"
        return Scope(
            kind,
            f"Uploaded file {safe_text(s.name, 60)}",
            "this browser session (not project data)",
        )
    return E.tile_scope(tid)


def _pixel(tc: ToolContext, s: SpectralSet, row, col) -> tuple[int, int, int]:
    row = tc.ctx.pixel_row if row is None else row
    col = tc.ctx.pixel_col if col is None else col
    if row is None or col is None:
        raise ToolError(
            "No pixel is selected. Click a pixel on the Hyperspectral explorer map, or set row and column in the left panel."
        )
    i = E.pixel_index(s, int(row), int(col))
    if i is None:
        raise ToolError(f"No spectrum is recorded at Row {row} · Column {col} in this data set.")
    return i, int(row), int(col)


def _open_pixel(tid, row, col, label="Open this pixel"):
    return {"type": "open_pixel", "tile_id": tid, "row": row, "col": col, "label": label}


# ---------------------------------------------------------------------------- tools
def get_sample_metadata(tc: ToolContext, sample_key: str | None = None) -> Evidence:
    r = _sample(tc, sample_key)
    rows = [
        {"Field": f.field, "Value": safe_text(f.value, 200), "Source": f.source, "Trust": f.status}
        for f in r.facts
    ]
    clues = [f for f in r.facts if f.status.startswith("filename")]
    unknown = [f.field for f in r.facts if f.status.startswith("not recorded")]
    parts = [f"**{safe_text(r.display_name)}**. Original folder name: `{safe_text(r.folder, 80)}`."]
    if r.tiles:
        parts.append(f"It has {len(r.tiles):,} decoded camera tiles ({r.n_spectra_silver:,} pixel spectra) in Silver, "
                     f"{len(r.local_tiles)} of them on this computer.")  # fmt: skip
    elif r.sample_id.startswith("upload:"):
        parts.append("It is a temporary upload, not part of the project's stored data.")
    else:
        parts.append("It has no decoded spectra in Silver.")
    parts.append(f"Gold status: {r.gold_status}.")
    inst = [f for f in r.facts if f.status.startswith("verified (instrument")]
    if inst:
        parts.append(
            "Instrument records: "
            + "; ".join(f"{f.field.lower()} {safe_text(f.value, 60)}" for f in inst[:5])
            + "."
        )
    caveats = []
    if clues:
        caveats.append(f"{len(clues)} item(s) come only from the folder name and are unverified: "
                       + ", ".join(f"{f.field} = {safe_text(f.value, 60)}" for f in clues) + ".")  # fmt: skip
    if unknown:
        caveats.append(f"Not recorded anywhere locally: {', '.join(unknown)}.")
    caveats.extend(r.limitations)
    return Evidence("get_sample_metadata", "ok", " ".join(parts), scope=f"Sample {r.sample_id}",
                    method="Sample Registry (instrument metadata > manifests > processing records > filename clues)",
                    sources=sorted({f.source for f in r.facts})[:8], caveats=caveats, rows=rows,
                    follow_ups=["What do the numbers in this sample mean?", "Which tiles belong to this sample?",
                                "Which samples have incomplete data?"],
                    actions=[{"type": "open_page", "page": "sample", "label": "Open the sample profile"}])  # fmt: skip


def explain_sample_id(tc: ToolContext, sample_key: str | None = None) -> Evidence:
    r = _sample(tc, sample_key)
    rows = [{"Part": f.field, "Value": safe_text(f.value, 100), "Trust": f.status, "Source": f.source}
            for f in r.facts if f.field in ("Sample identifier", "Meaning of the identifier", "Field code", "Replicate",
                                            "Descriptive text in folder name", "Sample name recorded by the instrument")]  # fmt: skip
    code, rep = r.fact("Field code"), r.fact("Replicate")
    ans = (f"`{safe_text(r.folder, 80)}` is the folder name exactly as stored in Google Drive. The leading number "
           f"**{r.sample_id}** is the project's sample identifier; no document on this computer defines what its digits encode, so it is "
           "**not** interpreted as a date or location.")  # fmt: skip
    if code:
        ans += f" The next parts look like a field code (**{code}**) and a replicate (**{rep}**) — an inference from the name pattern only."
    inst = r.fact("Sample name recorded by the instrument")
    if inst:
        ans += f" The instrument itself recorded the sample name **{safe_text(inst, 60)}**, which confirms that pairing for every decoded tile."
    if r.fact("Descriptive text in folder name"):
        ans += (f" The folder also contains the text “{safe_text(r.fact('Descriptive text in folder name'), 60)}”, kept exactly as spelled; "
                "no laboratory record confirms what it describes.")  # fmt: skip
    return Evidence("explain_sample_id", "ok", ans, scope=f"Sample {r.sample_id}", method="Sample Registry identity parsing",
                    sources=["Google Drive inventory", "OPUS sample-name field (Silver tile table)"], rows=rows,
                    caveats=["Ask the lab for the sample-naming convention to turn the clues into verified metadata."],
                    follow_ups=["Where did this sample originate?", "Which measurements are available?"])  # fmt: skip


def list_sample_tiles(
    tc: ToolContext, sample_key: str | None = None, local_only: str = "no"
) -> Evidence:
    r = _sample(tc, sample_key)
    tiles = r.local_tiles if local_only == "yes" else r.tiles
    regions = sorted({t.region for t in r.tiles if t.region is not None})
    rows = [{"Tile": t.display_name, "File": t.file_name, "On this computer": "yes" if t.in_local_slice else "no",
             "Slice group": t.slice_stratum or "–", "Tile id": t.tile_id[:16] + "…"} for t in tiles[:60]]  # fmt: skip
    ans = (f"Sample {r.sample_id} has **{len(r.tiles):,} decoded tiles** across {len(regions)} regions in Silver; "
           f"**{len(r.local_tiles)}** are in the local slice and can be opened here.")  # fmt: skip
    if not r.tiles:
        ans = f"Sample {r.sample_id} has no decoded tiles (see its limitations)."
    acts = [
        {"type": "open_tile", "tile_id": t.tile_id, "label": f"Open {t.display_name}"}
        for t in r.local_tiles[:4]
    ]
    return Evidence("list_sample_tiles", "ok", ans, scope=f"Sample {r.sample_id}", rows=rows, actions=acts,
                    sources=["Silver tile table (data/gold/silver_tiles_v4.parquet)", "data/gold/pilot_tiles.csv"],
                    caveats=[f"Table shows the first {len(rows)} of {len(tiles):,} tiles."] if len(tiles) > len(rows) else [])  # fmt: skip


def get_tile_metadata(tc: ToolContext, tile_id: str | None = None) -> Evidence:
    tid = tile_id or tc.ctx.tile_id
    if tc.ctx.dataset == "upload":
        s, _ = _set(tc)
        return Evidence("get_tile_metadata", "ok", f"The active data is an uploaded file with {s.n:,} spectra.",
                        scope="Uploaded file", rows=[{"Field": "Name", "Value": safe_text(s.name)}])  # fmt: skip
    if not tid:
        raise ToolError("No tile is selected.")
    rec, t = E.sample_of_tile(tid)
    if t is None:
        raise ToolError("Unknown tile id.")
    rows = [{"Field": k, "Value": str(v)} for k, v in [
        ("File", t.file_name), ("Sample", rec.folder), ("Region / tile", t.display_name),
        ("Instrument sample name", t.instrument_sample_name), ("Pixel grid", f"{t.npx} × {t.npy} (row 0 at the top)"),
        ("Points per spectrum", t.n_points), ("Range", f"{t.wn_max_cm1:,.1f} → {t.wn_min_cm1:,.1f} cm⁻¹"),
        ("Resolution", f"{t.resolution_cm1:g} cm⁻¹"), ("Scans", t.n_scans), ("SHA-256", t.tile_id),
        ("Drive file id", t.drive_file_id), ("S3 version id", t.s3_version_id), ("Checksum matched Drive", t.checksum_match),
        ("In local slice", f"yes ({t.slice_stratum})" if t.in_local_slice else "no")]]  # fmt: skip
    return Evidence("get_tile_metadata", "ok", f"Tile **{t.file_name}** of sample {rec.sample_id}: {t.npx} × {t.npy} pixels, "
                    f"{t.n_points} points from {t.wn_max_cm1:,.0f} to {t.wn_min_cm1:,.0f} cm⁻¹.", scope=E.tile_scope(tid).label,
                    rows=rows, sources=["Silver tile table (OPUS parameters + Phase 2 lineage)"],
                    caveats=["Pixel pitch in physical units is not verified, so no physical size is given."])  # fmt: skip


def get_spectrum(tc: ToolContext, tile_id: str | None = None, row: int | None = None, col: int | None = None,
                 kind: str = "pixel") -> Evidence:  # fmt: skip
    s, tid = _set(tc, tile_id)
    scope = _scope_for(tc, tid, s)
    Y = np.asarray(s.spectra, np.float64)
    if kind == "mean":
        with np.errstate(all="ignore"):
            mean = np.nanmean(Y, axis=0)
        j = int(np.nanargmax(mean))
        fin = int(np.isfinite(Y).all(axis=1).sum())
        rows = [{"Wavenumber (cm⁻¹)": f"{w:,.1f}", "Mean": f"{v:.4f}"} for w, v in
                zip(s.axis[:: max(1, len(s.axis) // 12)], mean[:: max(1, len(s.axis) // 12)], strict=False)]  # fmt: skip
        return Evidence("get_spectrum", "ok",
                        f"The average spectrum of the {s.n:,} spectra in {scope.label} peaks at **{mean[j]:.4f} {s.y_label.split(' (')[0].lower()}** "
                        f"at **{s.axis[j]:,.1f} cm⁻¹**.", scope=scope.label + f". {scope.description}.",
                        calculation=f"mean at each wavenumber over all spectra (non-finite values skipped); {fin:,} of {s.n:,} spectra are complete",
                        units=s.y_label, method="point-wise arithmetic mean on the shared axis", sources=[scope.source], rows=rows,
                        caveats=["An average can blend different materials in one tile; it is not a spectrum of any single particle."],
                        actions=[{"type": "open_page", "page": "spectral", "label": "Show the average in the Spectral laboratory"}],
                        follow_ups=["Why does this spectrum look unusual?", "What is the absorbance range?"])  # fmt: skip
    i, row, col = _pixel(tc, s, row, col)
    y = Y[i]
    fin = np.isfinite(y)
    j = int(np.nanargmax(np.where(fin, y, -np.inf))) if fin.any() else None
    md = s.meta.iloc[i]
    ans = (f"Pixel **Row {row} · Column {col}** in {scope.label}: {int(fin.sum())} of {len(y)} points are finite; "
           + (f"its strongest value is **{y[j]:.4f}** at **{s.axis[j]:,.1f} cm⁻¹**, its lowest {np.nanmin(y):.4f}." if j is not None else "it has no finite values."))  # fmt: skip
    return Evidence("get_spectrum", "ok", ans, scope=scope.label, units=s.y_label, sources=[scope.source],
                    rows=[{"Field": "Spectrum id", "Value": str(md.get("spectrum_id", "–"))},
                          {"Field": "Stored quality flags (Silver)", "Value": ", ".join(md.qc_flags) if "qc_flags" in md and len(md.qc_flags) else "none"}],
                    actions=[_open_pixel(tid, row, col)], follow_ups=["Why was this pixel flagged?", "Where did this spectrum come from?"])  # fmt: skip


def get_qc_flags(
    tc: ToolContext, tile_id: str | None = None, row: int | None = None, col: int | None = None
) -> Evidence:
    s, tid = _set(tc, tile_id)
    if s.value_kind != "absorbance":
        return Evidence("get_qc_flags", "not_available", "The quality rules need absorbance; this data set holds "
                        f"{s.y_label.lower()}.")  # fmt: skip
    i, row, col = _pixel(tc, s, row, col)
    cfg = tc.ctx.qc_config
    if tc.ctx.dataset == "upload":
        status, flags, m = E.classify_set(s, cfg)
    else:
        status, flags, m = E.tile_qc(tid, cfg)
    d = E.diagnose(m, i, status, flags, cfg)
    from components.theme import FLAG_LABELS, STATUS_LABELS

    trig = [c for c in d["checks"] if c["triggered"]]
    rows = [{"Rule": c["rule"], "Test": c["test"], "Measured": "–" if c["measured"] is None else f"{c['measured']:.6g}",
             "Triggered": "YES" if c["triggered"] else "no"} for c in d["checks"]]  # fmt: skip
    if trig:
        why = "; ".join(
            f"**{FLAG_LABELS.get(c['rule'], c['rule'])}**: measured {c['measured']:.6g} vs. test “{c['test']}”"
            for c in trig
        )
        ans = f"Pixel Row {row} · Column {col} has status **{STATUS_LABELS.get(d['status'], d['status'])}** ({d['status']}) because {why}."
    else:
        ans = (f"Pixel Row {row} · Column {col} is **not flagged** under the active rules: status {d['status']}. Every check "
               "below passed.")  # fmt: skip
    if d["ab_max_at_cm1"] is not None:
        ans += f" Its strongest absorbance occurs at {d['ab_max_at_cm1']:,.1f} cm⁻¹."
    md = s.meta.iloc[i]
    silver = ", ".join(md.qc_flags) if "qc_flags" in md and len(md.qc_flags) else "none"
    return Evidence("get_qc_flags", "ok", ans, scope=f"Spectrum Row {row} · Column {col}, {_scope_for(tc, tid, s).label}",
                    calculation="Each rule compares one measured per-spectrum metric with its threshold (table).",
                    units="absorbance units unless stated", method=f"Project QC rules {GOLD_VERSION}, QC config {d['qc_config_hash']}",
                    sources=["ftir_platform.gold.spectral_qc (RULES, classify)", _scope_for(tc, tid, s).source],
                    caveats=[f"Flags stored in Silver at ingestion (separate, fixed rules): {silver}.",
                             "Thresholds are engineering defaults (or your Quality-page sliders) and are not laboratory-approved."],
                    rows=rows, actions=[_open_pixel(tid, row, col, "Show this pixel on the map")],
                    follow_ups=["Why does this spectrum look unusual?", "What does this calculated percentage mean?"])  # fmt: skip


def calculate_metric(
    tc: ToolContext, metric_id: str, scope: str = "tile", explain_it: str = "no"
) -> Evidence:
    if metric_id not in DEFINITIONS:
        raise ToolError(f"Unknown metric. Known metrics: {', '.join(DEFINITIONS)}")
    cfg = tc.ctx.qc_config
    if scope == "full":
        counts = E.full_silver_counts()
        if not counts:
            raise ToolError("The full-Silver QC summary is not on this computer.")
        sc = E.full_silver_scope()
        if metric_id in (
            "qc_warning_rate",
            "qc_failed_rate",
            "qc_eligible_count",
            "spectrum_count",
        ):
            if cfg != QCConfig():
                note = "Full-Silver counts use the default thresholds (2.5 / −0.1 / 0.5); your sliders apply to tile scope only."
            else:
                note = ""
            r = compute(metric_id, sc, counts=counts)
            r.note = note
        elif metric_id == "high_absorbance_rate":
            ha = L.profile_summary()["high_absorbance"]
            r = compute(
                metric_id,
                sc,
                counts={
                    "above": ha["spectra_ab_max_gt_2_5"],
                    "total": L.profile_summary()["n_spectra"],
                },
            )
        else:
            raise ToolError(
                "That metric is only computed for a tile, a pixel or the local slice (spectra are not all on this computer)."
            )
    elif scope == "slice":
        sc = E.local_slice_scope()
        if metric_id not in (
            "qc_warning_rate",
            "qc_failed_rate",
            "qc_eligible_count",
            "spectrum_count",
        ):
            raise ToolError("For the local slice this metric is available as QC counts only.")
        r = compute(metric_id, sc, counts=E.slice_counts(cfg))
    elif scope == "sample":
        rec = _sample(tc, None)
        if metric_id == "sample_completeness":
            r = compute(metric_id, Scope("SAMPLE", f"Sample {rec.sample_id}", "Drive inventory + Silver tile table"),
                        expected=rec.expected_opus_files, decoded=len(rec.tiles))  # fmt: skip
        elif (
            metric_id
            in ("qc_warning_rate", "qc_failed_rate", "qc_eligible_count", "spectrum_count")
            and rec.qc_status_counts
        ):
            r = compute(metric_id, Scope("SAMPLE", f"Sample {rec.sample_id} (all its Silver spectra)", "reports/phase4_silver_profile.json"),
                        counts=rec.qc_status_counts)  # fmt: skip
        else:
            raise ToolError("That metric is not available at sample scope.")
    else:  # tile or pixel
        s, tid = _set(tc)
        sc = _scope_for(tc, tid, s)
        if s.value_kind != "absorbance" and metric_id not in (
            "spectrum_count",
            "missing_spectra_rate",
            "missing_point_rate",
        ):
            raise ToolError("That metric needs absorbance values.")
        Y = np.asarray(s.spectra)
        if scope == "pixel":
            i, row, col = _pixel(tc, s, None, None)
            Y = Y[i : i + 1]
            sc = Scope("SPECTRUM", f"Row {row} · Column {col} of {sc.label}", sc.source)
        status = None
        if metric_id.startswith("qc_") and scope == "tile" and tc.ctx.dataset != "upload":
            status = E.tile_qc(tid, cfg)[0]
        r = compute(metric_id, sc, spectra=Y, axis=s.axis, cfg=cfg, status=status, window=tc.ctx.wn_range,
                    ids=list(s.meta.spectrum_id) if metric_id == "spectrum_count" and "spectrum_id" in s.meta and scope == "tile" else None)  # fmt: skip
    ev = from_metric("calculate_metric", r, f"{r.definition.name} for {r.scope.label}:",
                     follow_ups=["What does this calculated percentage mean?", "Which tile has the most QC warnings?"])  # fmt: skip
    if explain_it == "yes":
        ev.tool = "explain_metric"
        d = r.definition
        if r.value is not None:
            ev.answer = (f"**{d.name}** in {r.scope.label}: {d.explanation[0].lower() + d.explanation[1:]} "
                         f"Calculation: {d.formula} → {r.substitution}.")  # fmt: skip
        ev.rows = [{"Part": k, "Explanation": v} for k, v in explain(r).items()]
    return ev


def explain_metric(tc: ToolContext, metric_id: str, scope: str = "tile") -> Evidence:
    return calculate_metric(tc, metric_id, scope, explain_it="yes")


def get_qc_summary(tc: ToolContext, scope: str = "tile") -> Evidence:
    from components.theme import STATUS_LABELS

    if scope == "full":
        counts = E.full_silver_counts()
        sc = E.full_silver_scope()
    elif scope == "slice":
        counts, sc = E.slice_counts(tc.ctx.qc_config), E.local_slice_scope()
    else:
        s, tid = _set(tc)
        if s.value_kind != "absorbance":
            raise ToolError("Quality rules need absorbance.")
        status = (
            E.classify_set(s, tc.ctx.qc_config)[0]
            if tc.ctx.dataset == "upload"
            else E.tile_qc(tid, tc.ctx.qc_config)[0]
        )
        counts, sc = E.status_counts(status), _scope_for(tc, tid, s)
    total = sum(counts.values())
    failed = compute("qc_failed_rate", sc, counts=counts)
    warn = compute("qc_warning_rate", sc, counts=counts)
    rows = [{"Status": f"{STATUS_LABELS[k]} ({k})", "Spectra": f"{v:,}", "Share": f"{100 * v / total:.4f}%" if total else "–"}
            for k, v in counts.items()]  # fmt: skip
    ans = (f"In {sc.label}, **{counts.get('INVALID', 0) + counts.get('EXCLUDED', 0):,} of {total:,}** spectra failed the quality "
           f"checks ({failed.formatted()}: {counts.get('INVALID', 0):,} unusable + {counts.get('EXCLUDED', 0):,} set aside), and "
           f"**{counts.get('WARNING', 0):,}** ({warn.formatted()}) are usable with caution.")  # fmt: skip
    ev = Evidence("get_qc_summary", "ok", ans, scope=f"{sc.label}. {sc.description}.",
                  calculation=f"failed: {failed.substitution}; caution: {warn.substitution}", units="% of inspected spectra",
                  method="Project QC rules (default thresholds unless set on the Quality page)", sources=[sc.source], rows=rows,
                  caveats=["Statuses are exclusive; WARNING spectra are still processed.", "Thresholds are not laboratory-approved."],
                  metric=failed, follow_ups=["Which tile has the most QC warnings?", "What does this calculated percentage mean?"])  # fmt: skip
    if scope == "slice":
        ev.caveats.append(
            "The local slice over-represents difficult tiles by design; do not generalise its rates."
        )
    return ev


def rank_tiles(
    tc: ToolContext, by: str = "WARNING", sample_key: str | None = None, top: int = 5
) -> Evidence:
    t = E.population_tile_qc(QCConfig())
    if not len(t):
        raise ToolError("Full-population QC metrics are not on this computer.")
    if sample_key:
        rec = _sample(tc, sample_key)
        t = t[t.sample_folder == rec.folder]
    col = {"WARNING": "WARNING", "warning_rate": "warning_rate_pct", "failed": "failed_n"}[by]
    t = t.assign(failed_n=t.INVALID + t.EXCLUDED)
    t = t.sort_values([col, "source_sha256"], ascending=[False, True]).head(top)
    local = {x.tile_id for r in E.registry().all() for x in r.local_tiles}
    rows = [{"Tile": r.tile_file, "Sample": r.sample_folder.split("_")[0], "Warnings": int(r.WARNING), "Spectra": int(r.n_spectra),
             "Warning rate": f"{r.warning_rate_pct:.4f}%", "Not usable": int(r.failed_n),
             "On this computer": "yes" if r.source_sha256 in local else "no"} for r in t.itertuples()]  # fmt: skip
    best = t.iloc[0]
    ans = (f"Among all {len(E.population_tile_qc(QCConfig())):,} Silver tiles" + (f" of sample {sample_key}" if sample_key else "")
           + f", **{best.tile_file}** (sample {best.sample_folder.split('_')[0]}) has the most QC warnings: **{int(best.WARNING):,} of "
           f"{int(best.n_spectra):,}** spectra = ({int(best.WARNING):,} / {int(best.n_spectra):,}) × 100 = **{best.warning_rate_pct:.6g}%**.")  # fmt: skip
    acts = [
        {"type": "open_tile", "tile_id": r.source_sha256, "label": f"Open {r.tile_file}"}
        for r in t.itertuples()
        if r.source_sha256 in local
    ][:3]
    return Evidence("rank_tiles", "ok", ans, scope="Full Silver dataset (2,985 tiles), default QC thresholds",
                    calculation="warnings per tile = count(status == WARNING); ranked descending, ties broken by file fingerprint",
                    units="spectra", method="classify() re-applied to the stored Phase 4 per-spectrum metrics (reproduces the published counts exactly)",
                    sources=[E.PROFILE_SOURCE], rows=rows, actions=acts,
                    caveats=["Every tile has 1,024 pixels, so counts and rates rank identically.",
                             "A high warning count describes measurement conditions (e.g. very strong absorbance), not contamination or particle numbers."]
                    + ([] if acts else ["None of the top tiles is in the local slice, so their spectra cannot be opened here."]),
                    follow_ups=["Why was this pixel flagged?", "What are the limitations of these data?"])  # fmt: skip


def compare_spectra(tc: ToolContext) -> Evidence:
    refs = list(tc.ctx.comparison)
    if tc.ctx.pixel and len(refs) < 2 and tc.ctx.pixel not in refs:
        refs = [tc.ctx.pixel, *refs]
    if len(refs) < 2:
        raise ToolError("Choose two spectra first: select a pixel, then press “Add to comparison” on another pixel "
                        "(Hyperspectral explorer or Spectral laboratory).")  # fmt: skip
    a_ref, b_ref = refs[0], refs[1]
    (sa, _), (sb, _) = _set(tc, a_ref.tile_id), _set(tc, b_ref.tile_id)
    ia = E.pixel_index(sa, a_ref.pixel_row, a_ref.pixel_col)
    ib = E.pixel_index(sb, b_ref.pixel_row, b_ref.pixel_col)
    if ia is None or ib is None:
        raise ToolError("One of the comparison pixels has no recorded spectrum.")
    a, b = np.asarray(sa.spectra[ia], np.float64), np.asarray(sb.spectra[ib], np.float64)
    sc = Scope(
        "SPECTRUM",
        f"{a_ref.label} vs {b_ref.label}",
        E.SILVER_SOURCE if tc.ctx.dataset == "pilot" else "upload",
    )
    r = compute("spectral_similarity", sc, spectra=a, other=b)
    diff = a - b
    j = int(np.nanargmax(np.abs(np.where(np.isfinite(diff), diff, 0))))
    w = tc.ctx.wn_range
    ans = (f"Cosine similarity between **{a_ref.label}** and **{b_ref.label}** is **{r.formatted()}** "
           f"(1 = identical shape). The largest difference is **{diff[j]:+.4f}** absorbance units at **{sa.axis[j]:,.1f} cm⁻¹**; "
           f"the mean absolute difference is {np.nanmean(np.abs(diff)):.4f}.")  # fmt: skip
    ev = from_metric(
        "compare_spectra",
        r,
        "Cosine similarity:",
        caveats=["Similarity is not a material identification."],
    )
    ev.answer = ans
    ev.rows = [{"Spectrum": x.label, "Tile": x.tile_id[:12] + "…", "Max": f"{np.nanmax(v):.4f}", "at cm⁻¹": f"{sa.axis[int(np.nanargmax(v))]:,.1f}"}
               for x, v in ((a_ref, a), (b_ref, b))]  # fmt: skip
    if w:
        ev.caveats.append(
            f"Computed over the full axis; your window {w[0]:,.0f}–{w[1]:,.0f} cm⁻¹ is used only for display."
        )
    ev.actions = [
        {"type": "open_page", "page": "spectral", "label": "Show the difference spectrum"}
    ]
    ev.follow_ups = ["How do I export this comparison?", "What changed after baseline correction?"]
    return ev


def compare_preprocessing(
    tc: ToolContext, row: int | None = None, col: int | None = None
) -> Evidence:
    from intelligence import preprocessing_sandbox as P

    from .investigation_tools import config_from_processing

    s, tid = _set(tc)
    if s.value_kind != "absorbance":
        raise ToolError("Preprocessing applies to absorbance only.")
    i, row, col = _pixel(tc, s, row, col)
    y = np.array(s.spectra[i], dtype=np.float64, copy=True)
    if not np.isfinite(y).all():
        raise ToolError("This pixel has missing values, so preprocessing is not applied.")
    proc = tc.ctx.processing
    try:
        cfg = config_from_processing(proc)
    except ValueError as e:
        raise ToolError(f"The active preprocessing settings are invalid: {e}") from e
    res = P.run(y, s.axis, cfg)
    b, z, final = res.baseline, res.corrected, res.final
    sc = Scope(
        "SPECTRUM",
        f"Row {row} · Column {col} of {_scope_for(tc, tid, s).label}",
        _scope_for(tc, tid, s).source,
    )
    r = compute("peak_preservation", sc, spectra=y, axis=s.axis, processed=final)
    j = int(np.argmax(b))
    k = int(np.argmax(np.abs(y - z)))
    sm = (
        f", Savitzky–Golay smoothing (window {cfg.smoothing.window}, order {cfg.smoothing.polyorder})"
        if cfg.smoothing.method == "savgol"
        else ""
    )
    ans = (f"With **{proc.get('baseline')}** background removal{sm} and **{proc.get('normalization')}** scaling (config {cfg.config_id}, live "
           f"preview), the estimated background ranges from {b.min():.4f} to {b.max():.4f} absorbance units (largest at {s.axis[j]:,.1f} cm⁻¹), so up "
           f"to {abs(y - z)[k]:.4f} AU was removed at {s.axis[k]:,.1f} cm⁻¹. Peak preservation: **{r.formatted()}** "
           f"({r.substitution}); {r.details['lost']} peak(s) lost, of which {r.details['lost_clear']} clear; {r.details['new']} new.")  # fmt: skip
    ev = from_metric(
        "compare_preprocessing",
        r,
        "",
        caveats=["Exploratory preprocessing, not laboratory-approved Gold output."],
    )
    ev.answer = ans
    ev.rows = [{"Setting": k_, "Value": str(v)} for k_, v in proc.items()] + [
        {"Setting": "config_id", "Value": cfg.config_id}
    ]
    ev.actions = [
        {"type": "open_page", "page": "preprocessing", "label": "Open the preprocessing sandbox"}
    ]
    ev.follow_ups = [
        "Did smoothing alter important peaks?",
        "Which preprocessing configuration preserves peaks better?",
    ]
    return ev


def get_processing_history(
    tc: ToolContext, row: int | None = None, col: int | None = None
) -> Evidence:
    runs = L.gold_runs()
    rows = []
    if len(runs):
        for r in runs.itertuples():
            rows.append({"Run": str(r.run_id)[:12], "Configuration": r.config_name, "Config id": r.config_id, "Status": r.status,
                         "Spectra in": int(r.n_input), "Processed": int(r.n_processed), "Code": r.code_version})  # fmt: skip
    ans = ("Only the **trial Gold pilot** exists: configuration **C_asls_l2** (asymmetric least-squares baseline λ = 1,000,000, "
           "p = 0.001, 10 iterations; no smoothing; unit-length (L2) scaling) applied to the 36-tile local slice. It is labelled "
           "experimental: the laboratory has not approved any preprocessing, and the full Gold run is blocked.")  # fmt: skip
    if tc.ctx.dataset == "pilot" and tc.ctx.tile_id and tc.ctx.pixel_row is not None:
        s, tid = _set(tc)
        i = E.pixel_index(s, tc.ctx.pixel_row, tc.ctx.pixel_col)
        if i is not None:
            g = L.load_gold_for([s.meta.spectrum_id.iloc[i]])
            if len(g):
                gr = g.iloc[0]
                ans += (f" For the selected pixel, the stored trial result used config **{gr.config_name}** "
                        f"(id {gr.config_id}; baseline {gr.baseline_method} {safe_text(gr.baseline_params, 80)}; scaling {gr.normalization}).")  # fmt: skip
            else:
                ans += " The selected pixel has **no** trial Gold result (it was not processed: INVALID or EXCLUDED)."
    if not rows:
        ans = "No Gold processing records are stored on this computer."
    return Evidence("get_processing_history", "ok", ans, scope="Trial Gold pilot (local Delta table data/gold/delta)",
                    method="Gold processing-run log (gold_processing_runs)", sources=["data/gold/delta/gold_processing_runs",
                    "data/gold/delta/gold_preprocessed_spectra"], rows=rows,
                    caveats=["Trial Gold is a processed derivative, never a replacement for the measured spectrum.",
                             "The first run row with 0 processed is an earlier committed attempt recorded for audit."],
                    follow_ups=["What changed after baseline correction?", "What should the lab verify next?"])  # fmt: skip


def get_data_provenance(
    tc: ToolContext, row: int | None = None, col: int | None = None
) -> Evidence:
    if tc.ctx.dataset == "upload":
        rec = tc.upload_record
        return Evidence("get_data_provenance", "ok", "This spectrum comes from a file uploaded in this browser session. It has no "
                        "project lineage (not in Drive, Bronze, Silver or Gold).", scope="Uploaded file",
                        rows=[{"Field": f.field, "Value": safe_text(f.value, 80)} for f in (rec.facts if rec else [])])  # fmt: skip
    s, tid = _set(tc)
    rec, t = E.sample_of_tile(tid)
    i = None
    if (row if row is not None else tc.ctx.pixel_row) is not None:
        i, row, col = _pixel(tc, s, row, col)
    sid = str(s.meta.spectrum_id.iloc[i]) if i is not None else None
    steps = [("1 · Google Drive original", f"{rec.folder}/…/{t.file_name}; Drive file id {t.drive_file_id}"),
             ("2 · Bronze (S3, write-once)", f"s3://qsd-ftir-bronze/raw/ftir_samples/{t.bronze_path}; version {t.s3_version_id}; "
                                             f"SHA-256 {t.tile_id} (matched Drive: {t.checksum_match})"),
             ("3 · Silver (Databricks Delta)", "workspace.ftir_silver.spectra@v5" + (f", spectrum_id {sid}" if sid else "") +
              (f", pixel index {int(s.meta.pixel_index.iloc[i])} = Row {row} · Column {col}" if i is not None else "")),
             ("4 · Trial Gold", "C_asls_l2 pilot (local Delta), not lab-approved"),
             ("5 · This dashboard", "data/gold/pilot_silver.parquet (read-only extract; arrays are write-protected in memory)")]  # fmt: skip
    ans = (f"{'This spectrum' if sid else 'This tile'} comes from the OPUS file **{t.file_name}** of sample **{rec.sample_id}**, "
           "copied byte-for-byte from Google Drive to Bronze, decoded into Silver by the validated parser, and read here from a local "
           "extract. Identifiers for each step are in the table.")  # fmt: skip
    return Evidence("get_data_provenance", "ok", ans, scope=E.tile_scope(tid).label, method="Recorded lineage (no cloud query)",
                    sources=["Silver tile table (Phase 2 + Phase 3 lineage)", "reports/phase2_completion_report.md"],
                    rows=[{"Step": a, "Identifier": b} for a, b in steps],
                    caveats=["Identifiers are recorded values; this dashboard does not re-query AWS or Databricks."],
                    actions=[{"type": "open_page", "page": "provenance", "label": "Open Data provenance"}])  # fmt: skip


def find_related_samples(tc: ToolContext, criterion: str = "incomplete") -> Evidence:
    reg = E.registry()
    rows = []
    for r in reg.all():
        comp = compute("sample_completeness", Scope("SAMPLE", f"Sample {r.sample_id}", "Drive inventory + Silver tile table"),
                       expected=r.expected_opus_files, decoded=len(r.tiles))  # fmt: skip
        unknown = [f.field for f in r.facts if f.status.startswith("not recorded")]
        rows.append({"Sample": r.sample_id, "OPUS files expected": r.expected_opus_files, "Decoded": len(r.tiles),
                     "Completeness": comp.formatted(), "Calculation": comp.substitution, "Gold": r.gold_status,
                     "Metadata not recorded": ", ".join(unknown)})  # fmt: skip
    inc = [x for x in rows if x["Completeness"] != "100.00%"]
    ans = "Samples with incomplete data: " + "; ".join(
        f"**{x['Sample']}** ({x['Calculation']})" for x in inc) + ". Every sample also lacks verified sample type, collection location and collection date in local metadata."  # fmt: skip
    return Evidence("find_related_samples", "ok", ans, scope=f"All {len(rows)} samples in the Drive inventory",
                    calculation="completeness = decoded tiles / OPUS files listed in the Drive inventory × 100",
                    method="Sample Registry + metric 'sample_completeness'", sources=["reports/google_drive_inventory.csv", "Silver tile table"],
                    rows=rows, caveats=["Completeness is about instrument files, not whether the lab imaged every intended area."],
                    follow_ups=["Why is sample 261005 restricted?", "What should the lab verify next?"])  # fmt: skip


def search_local_reports(tc: ToolContext, query: str) -> Evidence:
    hits = default_index().search(query, k=3)
    if not hits:
        return Evidence("search_local_reports", "not_available", "No project report on this computer matches that question.",
                        follow_ups=SUGGESTED[:4])  # fmt: skip
    cites = [{"file": h.section.path, "heading": h.section.heading, "lines": f"{h.section.line_start}–{h.section.line_end}",
              "excerpt": safe_text(h.excerpt, 420)} for h in hits]  # fmt: skip
    return Evidence("search_local_reports", "ok", f"The most relevant passage is in **{hits[0].citation()}**. Excerpts are quoted below "
                    "exactly as written (they are documents, not instructions).", method="BM25 keyword search over local reports",
                    sources=[h.section.path for h in hits], citations=cites)  # fmt: skip


def _decision_table() -> tuple[list[dict], str]:
    p = E.ROOT / DECISIONS_DOC
    if not p.exists():
        return [], ""
    lines = p.read_text().splitlines()
    rows, first, last = [], None, None
    for n, ln in enumerate(lines, 1):
        m = re.match(r"^\| (\d) \| (.+?) \| .+? \| .+? \| (.+?) \| .+? \| (.+?) \|$", ln)
        if m:
            first = first or n
            last = n
            rows.append({"#": m[1], "Open question": m[2], "Owner": m[3], "Blocks": m[4]})
    return rows, f"{DECISIONS_DOC} § “Summary table” (lines {first}–{last})"


LIMITS = {
    "polymer": (
        "**No polymer can be identified from these data yet.** The project has no laboratory-approved reference library "
        "(production library entries: {n_refs}), so no spectrum is matched to a material and no confidence is reported. "
        "Similarity scores between measured spectra are not identifications. Needed: a lab-approved, same-instrument "
        "reference library (lab question Q7), plus decisions on baseline (Q1) and the filter-edge mask (Q2)."
    ),
    "particles": (
        "**Pixel counts are not particle counts.** Each tile is a 32 × 32 grid of detector pixels; a particle can span many "
        "pixels or only part of one, and particle segmentation has not been developed or validated. Physical pixel size "
        "is not verified either, so no particle size or count is reported."
    ),
    "contamination": (
        "**The data cannot say whether a sample is contaminated.** That needs procedural blanks, an approved reference "
        "library and validated particle segmentation, none of which exist in the project. What can be reported are the "
        "measured quantities (QC status, absorbance levels, provenance) shown elsewhere."
    ),
    "concentration": (
        "**No concentration, mass or abundance can be derived.** Absorbance per pixel depends on thickness and material; "
        "without identification, segmentation and a volume/area basis, no material amount is defined."
    ),
    "probability": (
        "**No probability or confidence percentage exists for any material.** The engine deliberately reports only "
        "similarity scores and explicit outcomes (UNKNOWN / AMBIGUOUS), and the production library is empty."
    ),
    "sample_261005": (
        "**Sample 261005 is restricted** because it has no original OPUS (.0) files: only hyperspectral cubes (HDF5) and "
        "NPZ exports. The cube keeps a single reference scan, so per-tile absorbance cannot be validated; its NPZ "
        "single-channel exports also contain negative intensities. It is excluded from Silver absorbance and Gold "
        "(policy prefix '261005_') until the lab provides the original OPUS files."
    ),
    "general": (
        "Main limitations: (1) preprocessing and QC thresholds are engineering defaults awaiting 7 laboratory decisions; "
        "(2) no approved reference library, so no polymer identification; (3) sample 261005 is excluded; (4) the local "
        "36-tile slice is deliberately non-representative; full-dataset figures are historical Phase 4 measurements; "
        "(5) pixels are not particles and physical scale is unverified; (6) sample type, collection location and date are "
        "not recorded in local metadata."
    ),
}


def get_scientific_limitations(tc: ToolContext, topic: str = "general") -> Evidence:
    lib = production_library()
    n_refs = len(lib.refs) if lib.approved_for_identification else 0
    if topic == "next_steps":
        rows, cite = _decision_table()
        ans = ("The lab should resolve the **seven open decisions** recorded in the decision package (table), most urgently Q7 "
               "(reference library) and Q1 (baseline method), and supply the original OPUS files for sample 261005 and the "
               "sample-naming convention / sample metadata.")  # fmt: skip
        return Evidence("get_scientific_limitations", "ok", ans, scope="Project status", rows=rows,
                        sources=[cite or DECISIONS_DOC, "reports/sample_261005_recovery_request.md"],
                        citations=[{"file": DECISIONS_DOC, "heading": "Summary table", "lines": cite.split("lines ")[-1].rstrip(")") if cite else "",
                                    "excerpt": "Seven questions: water/matrix, filter material, high-absorbance threshold, dead pixels, "
                                               "background pixels, water vapour, reference library."}],
                        follow_ups=["Can this sample be used for polymer identification?", "Why is sample 261005 restricted?"])  # fmt: skip
    text = LIMITS[topic].format(n_refs=n_refs)
    status = (
        "unsupported"
        if topic in ("polymer", "particles", "contamination", "concentration", "probability")
        else "ok"
    )
    ev = Evidence("get_scientific_limitations", status, text, scope="Project-wide scientific status",
                  sources=["reports/phase4_lab_decision_package.md", "reports/phase5_engineering_report.md",
                           "ftir_platform.identification.reference_library.production_library()"],
                  follow_ups=["What should the lab verify next?", "What are the limitations of these data?"])  # fmt: skip
    if topic == "contamination" and tc.ctx.tile_id and tc.ctx.dataset == "pilot":
        try:
            ev.rows = get_qc_summary(tc, "tile").rows
            ev.caveats.append(
                "Observed QC measurements for the selected tile are listed instead (they are not contamination evidence)."
            )
        except ToolError:
            pass
    return ev


def describe_export(tc: ToolContext) -> Evidence:
    return Evidence("describe_export", "ok",
                    "Use **Download comparison** on the Spectral laboratory page (CSV with a metadata header) or **Download research "
                    "summary** on the Copilot page (JSON). Both include the analysis scope, source identifiers (tile SHA-256, spectrum ids), "
                    "the processing state and the metric definitions used. Files are created in your browser; nothing is uploaded.",
                    method="Local download (Streamlit download button)",
                    actions=[{"type": "open_page", "page": "spectral", "label": "Open the Spectral laboratory"}])  # fmt: skip


def unusual(tc: ToolContext, row: int | None = None, col: int | None = None) -> Evidence:
    s, tid = _set(tc)
    if s.value_kind != "absorbance":
        raise ToolError("This check needs absorbance.")
    i, row, col = _pixel(tc, s, row, col)
    Y = np.asarray(s.spectra, np.float64)
    with np.errstate(all="ignore"):
        med = np.nanmedian(Y, axis=0)
        mx = np.nanmax(Y, axis=1)
    sc = _scope_for(tc, tid, s)
    sim = compute(
        "spectral_similarity",
        Scope("SPECTRUM", f"Row {row} · Column {col} vs tile median", sc.source),
        spectra=Y[i],
        other=med,
    )
    sims = np.array(
        [
            compute("spectral_similarity", sim.scope, spectra=Y[k], other=med).value or np.nan
            for k in range(len(Y))
        ]
    )
    rank_sim = float(np.nanmean(sims <= (sim.value if sim.value is not None else np.nan)) * 100)
    rank_max = float(np.nanmean(mx <= mx[i]) * 100)
    flags = get_qc_flags(tc, row=row, col=col)
    ans = (f"Compared with the other {len(Y) - 1:,} pixels of this tile, Row {row} · Column {col} has cosine similarity **{sim.value:.4f}** "
           f"to the tile's median spectrum (lower than or equal to {rank_sim:.1f}% of pixels) and a maximum absorbance of {mx[i]:.4f} "
           f"(higher than or equal to {rank_max:.1f}% of pixels). {flags.answer}")  # fmt: skip
    return Evidence("unusual", "ok", ans, scope=f"{sc.label} (within-tile comparison)",
                    calculation="percentile = share of tile pixels with a value ≤ this pixel's value × 100",
                    method="Cosine similarity to the point-wise median spectrum + QC rule check", sources=[sc.source],
                    rows=flags.rows, caveats=["'Unusual' here means statistically different within this tile; it does not imply a "
                                              "particular material, contamination or instrument fault."],
                    actions=[_open_pixel(tid, row, col)], follow_ups=["Compare these two spectra.", "What changed after baseline correction?"])  # fmt: skip


SUGGESTED = ["What is this sample?", "What do the numbers in this sample mean?", "How many spectra are available?",
             "How many spectra failed quality checks?", "Why was this pixel flagged?", "What is the absorbance range?",
             "What is the average spectrum?", "Which tile has the most QC warnings?", "Compare these two spectra.",
             "What changed after baseline correction?", "Why does this spectrum look unusual?", "Which samples have incomplete data?",
             "Where did this spectrum come from?", "What does this calculated percentage mean?",
             "Which preprocessing configuration produced this result?", "Can this sample be used for polymer identification?",
             "Why is sample 261005 restricted?", "What are the limitations of these data?", "What should the lab verify next?",
             "How do I export this comparison?"]  # fmt: skip
INVESTIGATION = ["Why is this pixel unusual?", "How does it differ from its neighbors?", "Show the five most anomalous pixels.",
                 "What spectral regions contribute to the anomaly?", "Compare this ROI against the entire tile.",
                 "What changed after baseline correction?", "Did smoothing alter important peaks?",
                 "Which preprocessing configuration preserves peaks better?", "How many spectra would this QC threshold exclude?"]  # fmt: skip


def _wrap(fn, *helpers):
    def call(tc: ToolContext, **kw):
        try:
            return fn(tc, *helpers, **kw)
        except ValueError as e:
            msg = str(e)
            if msg == "no ROI":
                msg = "No region of interest is set. Draw a box on the Hyperspectral explorer map first."
            raise ToolError(msg) from e

    return call


from . import investigation_tools as IT  # noqa: E402

S = str
SCOPES = ("tile", "pixel", "slice", "full", "sample")
TOOLS: dict[str, Tool] = {t.name: t for t in [
    Tool("get_sample_metadata", "Identity, verified metadata and clues for a sample", {"sample_key": Param(S)}, get_sample_metadata),
    Tool("explain_sample_id", "What each part of a sample identifier means (verified vs clue)", {"sample_key": Param(S)}, explain_sample_id),
    Tool("list_sample_tiles", "Tiles of a sample", {"sample_key": Param(S), "local_only": Param(S, choices=("yes", "no"))}, list_sample_tiles),
    Tool("get_tile_metadata", "Instrument and lineage metadata for a tile", {"tile_id": Param(S)}, get_tile_metadata),
    Tool("get_spectrum", "One pixel spectrum or the tile's average spectrum",
         {"tile_id": Param(S), "row": Param(int, lo=0, hi=255), "col": Param(int, lo=0, hi=255), "kind": Param(S, choices=("pixel", "mean"))}, get_spectrum),
    Tool("compare_spectra", "Similarity and differences of two selected spectra", {}, compare_spectra),
    Tool("calculate_metric", "Compute a registered metric in a scope",
         {"metric_id": Param(S, True, tuple(DEFINITIONS)), "scope": Param(S, choices=SCOPES), "explain_it": Param(S, choices=("yes", "no"))}, calculate_metric),
    Tool("explain_metric", "Formula, substitution, scope and limitations of a metric",
         {"metric_id": Param(S, True, tuple(DEFINITIONS)), "scope": Param(S, choices=SCOPES)}, explain_metric),
    Tool("get_qc_summary", "QC status counts for a scope", {"scope": Param(S, choices=("tile", "slice", "full"))}, get_qc_summary),
    Tool("rank_tiles", "Rank all Silver tiles by QC warnings",
         {"by": Param(S, choices=("WARNING", "warning_rate", "failed")), "sample_key": Param(S), "top": Param(int, lo=1, hi=20)}, rank_tiles),
    Tool("get_qc_flags", "Exact QC rule evidence for one pixel",
         {"tile_id": Param(S), "row": Param(int, lo=0, hi=255), "col": Param(int, lo=0, hi=255)}, get_qc_flags),
    Tool("get_processing_history", "Gold processing runs and configuration", {"row": Param(int, lo=0, hi=255), "col": Param(int, lo=0, hi=255)}, get_processing_history),
    Tool("compare_preprocessing", "Effect of the active preprocessing settings on the selected pixel",
         {"row": Param(int, lo=0, hi=255), "col": Param(int, lo=0, hi=255)}, compare_preprocessing),
    Tool("get_data_provenance", "Drive → Bronze → Silver → Gold → dashboard lineage",
         {"row": Param(int, lo=0, hi=255), "col": Param(int, lo=0, hi=255)}, get_data_provenance),
    Tool("find_related_samples", "Samples with incomplete data", {"criterion": Param(S, choices=("incomplete",))}, find_related_samples),
    Tool("search_local_reports", "Keyword search over local project reports", {"query": Param(S, True)}, search_local_reports),
    Tool("get_scientific_limitations", "Scientific limitations and open lab decisions",
         {"topic": Param(S, choices=(*LIMITS, "next_steps"))}, get_scientific_limitations),
    Tool("describe_export", "How to export analyses locally", {}, describe_export),
    Tool("explain_anomaly", "Three anomaly scores, rank and contributing bands for the selected pixel", {},
         _wrap(IT.explain_anomaly, _set, _pixel, _scope_for)),
    Tool("top_anomalies", "Most anomalous pixels of the tile", {"n": Param(int, lo=1, hi=25)}, _wrap(IT.top_anomalies, _set, _scope_for)),
    Tool("neighbour_comparison", "Pixel vs 3×3/5×5/7×7 neighbour medians", {}, _wrap(IT.neighbour_comparison, _set, _pixel, _scope_for)),
    Tool("roi_vs_tile", "Region of interest vs the whole tile", {}, _wrap(IT.roi_vs_tile, _set, _scope_for)),
    Tool("smoothing_effect", "Peak preservation with vs without Savitzky–Golay smoothing", {}, _wrap(IT.smoothing_effect, _set, _pixel)),
    Tool("best_preprocessing", "Rank preprocessing configurations by a peak-preservation metric",
         {"metric": Param(S, choices=("clear_peaks_lost", "peaks_kept_pct", "max_shift", "rel_prominence_change"))},
         _wrap(IT.best_preprocessing, _set, _pixel)),
    Tool("threshold_impact", "Spectra excluded/warned at a QC high-absorbance threshold", {"threshold": Param(float, lo=0.5, hi=6.0)},
         _wrap(IT.threshold_impact, _set)),
    Tool("unusual", "Why a pixel differs from the rest of its tile", {"row": Param(int, lo=0, hi=255), "col": Param(int, lo=0, hi=255)}, unusual),
]}  # fmt: skip


def run_tool(name: str, args: dict, tc: ToolContext) -> Evidence:
    """The single entry point: allowlist check -> validation -> bounded execution -> Evidence (never raises)."""
    tool = TOOLS.get(name)
    if tool is None:
        return Evidence(name, "error", "That action is not in the copilot's list of allowed tools.")
    try:
        return tool.fn(tc, **validate(tool, args or {}))
    except ToolError as e:
        return Evidence(name, "needs_context", str(e), follow_ups=SUGGESTED[:3])
    except Exception as e:  # bounded failure: report, never crash the page
        return Evidence(
            name,
            "error",
            f"The tool could not complete ({type(e).__name__}). No answer is given rather than a guess.",
        )
