"""Central Scientific Metric Registry: one definition + one calculation per metric.

Cards, tables, charts, exports and the Research Copilot all call `compute()` here, so the same inputs always
give the same number, the same formula text and the same substitution ("84 / 1,024 x 100 = 8.203125%").

Every result carries a Scope saying exactly which population the number describes. Scopes are never mixed in
one denominator.
"""

from __future__ import annotations

import warnings
from dataclasses import asdict, dataclass, field

import numpy as np

from ftir_platform.gold.configuration import QCConfig
from ftir_platform.gold.preprocessing import peak_preservation
from ftir_platform.gold.spectral_qc import classify, spectrum_metrics

REGISTRY_VERSION = "ftir_dashboard.metrics/1.0.0"

# ---------------------------------------------------------------------------- scopes
SCOPE_KINDS = {
    "FULL_SILVER": "Full Silver dataset (all 3,056,640 spectra; metrics measured in Phase 4)",
    "LOCAL_SLICE": "Local 36-tile slice (deliberately chosen clean, difficult and random tiles; NOT representative)",
    "SAMPLE": "One sample",
    "TILE": "One tile (one OPUS file, 32 × 32 pixels)",
    "SPECTRUM": "One pixel spectrum",
    "TRIAL_GOLD": "Trial Gold pilot (processed derivative, not laboratory-approved)",
    "UPLOAD": "Uploaded file (this computer only, temporary)",
    "SYNTHETIC": "Synthetic fixture (NOT laboratory data)",
}


@dataclass(frozen=True)
class Scope:
    kind: str
    label: str  # e.g. "Tile RN0706-5_Rep1_reg4_7 (sample 261008)"
    source: str  # dataset/version the inputs came from

    def __post_init__(self):
        if self.kind not in SCOPE_KINDS:
            raise ValueError(f"unknown scope kind {self.kind}")

    @property
    def description(self) -> str:
        return SCOPE_KINDS[self.kind]

    @property
    def representative(self) -> bool:
        return self.kind == "FULL_SILVER"


@dataclass(frozen=True)
class MetricDefinition:
    metric_id: str
    name: str
    explanation: str
    why: str
    formula: str
    inputs: tuple[str, ...]
    units: str
    numerator: str | None
    denominator: str | None
    aggregation: str
    null_rule: str
    assumptions: tuple[str, ...]
    limitations: tuple[str, ...]
    status: str  # "project rule" | "experimental (not lab-approved)"
    version: str = REGISTRY_VERSION


@dataclass
class MetricResult:
    metric_id: str
    value: float | int | None
    units: str
    scope: Scope
    numerator: float | int | None = None
    denominator: float | int | None = None
    substitution: str = ""
    details: dict = field(default_factory=dict)
    note: str = ""

    @property
    def definition(self) -> MetricDefinition:
        return DEFINITIONS[self.metric_id]

    def formatted(self) -> str:
        if self.value is None:
            return "not defined"
        if self.units == "%":
            return f"{self.value:.2f}%"
        if isinstance(self.value, int | np.integer):
            return f"{int(self.value):,}"
        return f"{self.value:.4g}" + (
            f" {self.units}" if self.units not in ("count", "no unit", "ratio", "") else ""
        )

    def to_dict(self) -> dict:
        d = {"metric_id": self.metric_id, "name": self.definition.name, "value": _plain(self.value),
             "units": self.units, "numerator": _plain(self.numerator), "denominator": _plain(self.denominator),
             "substitution": self.substitution, "formula": self.definition.formula,
             "scope_kind": self.scope.kind, "scope": self.scope.label, "scope_description": self.scope.description,
             "source": self.scope.source, "status": self.definition.status, "registry_version": REGISTRY_VERSION,
             "note": self.note}  # fmt: skip
        d.update({f"detail_{k}": _plain(v) for k, v in self.details.items()})
        return d


def _plain(v):
    if isinstance(v, np.generic):
        return v.item()
    return v


def _d(**kw) -> MetricDefinition:
    kw["inputs"] = tuple(kw.get("inputs", ()))
    kw["assumptions"] = tuple(kw.get("assumptions", ()))
    kw["limitations"] = tuple(kw.get("limitations", ()))
    return MetricDefinition(**kw)


QC_RULE_NOTE = (
    "Project QC rules (ftir_platform.gold.spectral_qc) with the default thresholds unless stated."
)
EXPERIMENTAL = "experimental (not lab-approved)"
RULE = "project rule"

DEFINITIONS: dict[str, MetricDefinition] = {d.metric_id: d for d in [
    _d(metric_id="spectrum_count", name="Spectrum count",
       explanation="Number of unique spectrum identifiers in the scope.",
       why="Every rate below is a share of some population; this is that population's size.",
       formula="count(distinct spectrum_id)", inputs=["spectrum_id"], units="count", numerator=None, denominator=None,
       aggregation="count over the scope", null_rule="Missing identifiers are not counted.",
       assumptions=["One spectrum per FPA pixel; identifiers are unique (verified for all of Silver)."],
       limitations=["A pixel count is not a particle count."], status=RULE),
    _d(metric_id="qc_eligible_count", name="Spectra ready for analysis",
       explanation="Spectra that pass every QC rule with no flag (status ELIGIBLE).",
       why="Only these spectra are used without caveats in downstream analysis.",
       formula="count(status == ELIGIBLE)", inputs=["absorbance", "QC thresholds"], units="count",
       numerator="ELIGIBLE spectra", denominator=None, aggregation="count", null_rule="Spectra with missing values are INVALID, never ELIGIBLE.",
       assumptions=[QC_RULE_NOTE], limitations=["Thresholds are engineering defaults awaiting lab approval."], status=EXPERIMENTAL),
    _d(metric_id="qc_warning_rate", name="Usable-with-caution rate",
       explanation="Share of inspected spectra that carry at least one warning flag but are still processed (status WARNING).",
       why="Shows how often a researcher must read a caveat before using a spectrum.",
       formula="WARNING spectra / all inspected spectra × 100", inputs=["QC status per spectrum"], units="%",
       numerator="spectra with status WARNING", denominator="all spectra inspected in the scope",
       aggregation="ratio of counts", null_rule="Every spectrum receives exactly one status; none are dropped from the denominator.",
       assumptions=[QC_RULE_NOTE, "Statuses are mutually exclusive: INVALID > EXCLUDED > WARNING > ELIGIBLE."],
       limitations=["Thresholds are engineering defaults awaiting lab approval."], status=EXPERIMENTAL),
    _d(metric_id="qc_failed_rate", name="Not-usable rate",
       explanation="Share of inspected spectra that failed QC: unusable (INVALID: missing values or flat) or set aside (EXCLUDED: opaque across most of the range).",
       why="These spectra are not processed into Gold at all.",
       formula="(INVALID + EXCLUDED spectra) / all inspected spectra × 100", inputs=["QC status per spectrum"], units="%",
       numerator="spectra with status INVALID or EXCLUDED", denominator="all spectra inspected in the scope",
       aggregation="ratio of counts", null_rule="Spectra with any missing value count as INVALID.",
       assumptions=[QC_RULE_NOTE], limitations=["Thresholds are engineering defaults awaiting lab approval."], status=EXPERIMENTAL),
    _d(metric_id="high_absorbance_rate", name="High-absorbance rate",
       explanation="Share of spectra whose strongest absorbance exceeds the high-absorbance threshold.",
       why="Above ~2.5 absorbance less than 0.3% of light reaches the detector, so band shapes become unreliable.",
       formula="spectra with max(absorbance) > threshold / spectra with at least one finite value × 100",
       inputs=["absorbance", "threshold"], units="%", numerator="spectra with max absorbance above the threshold",
       denominator="spectra with at least one finite absorbance value", aggregation="ratio of counts",
       null_rule="Non-finite points are ignored when taking the maximum; all-missing spectra leave the denominator.",
       assumptions=["Strict inequality (>)."], limitations=["The 6.6% full-Silver figure does not apply to individual samples or tiles."],
       status=RULE),
    _d(metric_id="missing_spectra_rate", name="Spectra containing missing values",
       explanation="Share of spectra with at least one missing or non-finite (NaN/∞) point.",
       why="Such spectra cannot be processed numerically.", formula="spectra with ≥1 non-finite point / all spectra × 100",
       inputs=["measurement vector"], units="%", numerator="spectra with ≥1 non-finite point", denominator="all spectra in the scope",
       aggregation="ratio of counts", null_rule="Defines missingness itself.", assumptions=[],
       limitations=["Counts spectra, not points: see 'Missing spectral data points'."], status=RULE),
    _d(metric_id="missing_point_rate", name="Missing spectral data points",
       explanation="Share of all individual spectral points that are missing or non-finite.",
       why="Separates a few broken spectra from widespread small gaps.", formula="non-finite points / (spectra × points per spectrum) × 100",
       inputs=["measurement vector"], units="%", numerator="non-finite points", denominator="all points in the scope",
       aggregation="ratio of counts", null_rule="Defines missingness itself.", assumptions=[], limitations=[], status=RULE),
    _d(metric_id="mean_absorbance", name="Mean absorbance",
       explanation="Average of all finite absorbance values over the spectra and wavenumber window in scope.",
       why="Summarises how strongly the material in scope absorbs in that window.",
       formula="sum(finite absorbance values in window) / number of finite values in window",
       inputs=["absorbance", "wavenumber window"], units="absorbance units", numerator="sum of finite values",
       denominator="number of finite values", aggregation="mean over spectra × points",
       null_rule="Non-finite values are excluded from numerator and denominator.",
       assumptions=["All spectra share one wavenumber axis (verified: single Silver grid)."],
       limitations=["Only defined for absorbance; never mixed with single-channel or transmittance values."], status=RULE),
    _d(metric_id="max_absorbance", name="Maximum absorbance",
       explanation="Largest finite absorbance value in the scope.", why="Shows whether the detector approached saturation.",
       formula="max(finite absorbance values)", inputs=["absorbance"], units="absorbance units", numerator=None, denominator=None,
       aggregation="maximum", null_rule="Non-finite values are ignored.", assumptions=[],
       limitations=["Dead-pixel placeholder values (≈6) are real stored values and are included; QC marks them INVALID only if flat."],
       status=RULE),
    _d(metric_id="snr_median", name="Signal-to-noise ratio (median)",
       explanation="Median of per-spectrum signal / noise, using the Phase 4 engineering definition.",
       why="Low values mean peaks are hard to separate from detector noise.",
       formula="median over spectra of [ (max absorbance in 2800–3100 or 1200–1800 cm⁻¹ − median in 1950–2150 cm⁻¹) / (std of 2nd difference in 1950–2150 cm⁻¹ / √6) ]",
       inputs=["absorbance"], units="ratio (no unit)", numerator="signal (absorbance units)", denominator="noise (absorbance units)",
       aggregation="median of per-spectrum ratios", null_rule="Spectra with zero or undefined noise are excluded.",
       assumptions=["1950–2150 cm⁻¹ is assumed band-free for these samples (engineering choice)."],
       limitations=["Not a laboratory-approved noise definition; the quiet window may contain real bands for some materials."],
       status=EXPERIMENTAL),
    _d(metric_id="baseline_drift_median", name="Baseline drift (median)",
       explanation="Median difference between the mean absorbance at the high-wavenumber end (3850–3990 cm⁻¹) and the low end (1200–1300 cm⁻¹).",
       why="Large drift indicates sloping backgrounds (scattering, thickness) that baseline correction must remove.",
       formula="median over spectra of [ mean(AB in 3850–3990) − mean(AB in 1200–1300) ]", inputs=["absorbance"],
       units="absorbance units", numerator=None, denominator=None, aggregation="median",
       null_rule="Non-finite values are ignored inside each window.", assumptions=["Both end windows are treated as baseline-only."],
       limitations=["Experimental definition; real bands at the low end inflate it."], status=EXPERIMENTAL),
    _d(metric_id="peak_preservation", name="Peak preservation",
       explanation="Share of peaks in the measured spectrum that are still present after preprocessing.",
       why="Preprocessing must not erase the features used for identification.",
       formula="matched peaks / peaks in measured spectrum × 100 (match window ±2 points = ±6.3 cm⁻¹; peaks need prominence ≥ max(5 × noise, 2% of range))",
       inputs=["measured spectrum", "processed spectrum"], units="%", numerator="matched peaks", denominator="peaks in the measured spectrum",
       aggregation="per spectrum", null_rule="Undefined (not shown) when the measured spectrum has no detectable peaks.",
       assumptions=["Peak positions compared on the shared native grid."],
       limitations=["Engineering indicator; peak detection thresholds are not lab-approved."], status=EXPERIMENTAL),
    _d(metric_id="spectral_similarity", name="Spectral similarity (cosine)",
       explanation="Cosine of the angle between two spectra on their shared finite points (1 = identical shape).",
       why="Quantifies how alike two measured spectra are.",
       formula="Σ a·b / (‖a‖ ‖b‖) over points finite in both", inputs=["two spectra on the same axis"], units="no unit (−1 to 1)",
       numerator="Σ a·b", denominator="‖a‖ ‖b‖", aggregation="per pair", null_rule="Points missing in either spectrum are excluded.",
       assumptions=["Same wavenumber grid."],
       limitations=["A similarity score is NOT a polymer confidence and NOT a probability."], status=RULE),
    _d(metric_id="sample_completeness", name="Sample decoding completeness",
       explanation="Share of the sample's original OPUS files (listed in the Google Drive inventory) that were decoded into Silver.",
       why="Shows whether every instrument file of the sample is available for analysis.",
       formula="OPUS files decoded into Silver / OPUS (.0) files listed in the Drive inventory × 100",
       inputs=["Drive inventory", "Silver tile table"], units="%", numerator="tiles decoded into Silver",
       denominator="OPUS files in the Drive inventory (the expected inventory)", aggregation="per sample",
       null_rule="Not defined when the sample has no OPUS files (no expected inventory).",
       assumptions=["The Drive inventory is the complete expected set of instrument files."],
       limitations=["Does not judge whether the lab measured every region it intended to."], status=RULE),
]}  # fmt: skip


# ---------------------------------------------------------------------------- calculations
def _pct(num, den) -> float | None:
    return None if not den else 100.0 * num / den


def _sub_pct(num, den, val) -> str:
    return (
        f"({num:,} / {den:,}) × 100 = {val:.10g}%"
        if val is not None
        else f"denominator is {den}: not defined"
    )


def qc_status(spectra, axis, cfg: QCConfig | None = None):
    """Status + flags + metrics with the project QC rules (copies input; never modifies it)."""
    cfg = cfg or QCConfig()
    m = spectrum_metrics(
        np.array(spectra, dtype=np.float64, copy=True),
        np.asarray(axis, float),
        high_ab=cfg.high_ab_threshold,
    )
    status, flags = classify(m, cfg)
    return status, flags, m


def compute(metric_id: str, scope: Scope, *, spectra=None, axis=None, ids=None, status=None, cfg: QCConfig | None = None,
            window: tuple[float, float] | None = None, other=None, processed=None, counts: dict | None = None,
            expected: int | None = None, decoded: int | None = None) -> MetricResult:  # fmt: skip
    """Compute one registered metric. Inputs are never modified."""
    if metric_id not in DEFINITIONS:
        raise KeyError(f"unknown metric {metric_id}")
    d = DEFINITIONS[metric_id]
    cfg = cfg or QCConfig()
    Y = None if spectra is None else np.asarray(spectra, dtype=np.float64)
    if Y is not None and Y.ndim == 1:
        Y = Y[None]
    if metric_id == "spectrum_count":
        if ids is not None:
            arr = [i for i in ids if i is not None and str(i) != "nan"]
            v = len(set(arr))
            return MetricResult(metric_id, v, "count", scope, substitution=f"count(distinct ids) = {v:,}",
                                details={"rows": len(list(ids))})  # fmt: skip
        if counts is not None:
            v = int(sum(counts.values()))
            return MetricResult(
                metric_id,
                v,
                "count",
                scope,
                substitution=" + ".join(f"{c:,}" for c in counts.values()) + f" = {v:,}",
            )
        v = int(Y.shape[0])
        return MetricResult(metric_id, v, "count", scope, substitution=f"rows = {v:,}")
    if metric_id in ("qc_eligible_count", "qc_warning_rate", "qc_failed_rate"):
        if counts is None:
            if status is None:
                status, _, _ = qc_status(Y, axis, cfg)
            st = np.asarray(status)
            counts = {
                k: int((st == k).sum()) for k in ("ELIGIBLE", "WARNING", "EXCLUDED", "INVALID")
            }
        total = int(sum(counts.values()))
        if metric_id == "qc_eligible_count":
            v = counts.get("ELIGIBLE", 0)
            return MetricResult(metric_id, v, "count", scope, numerator=v, denominator=total,
                                substitution=f"count(ELIGIBLE) = {v:,} of {total:,} inspected", details=dict(counts))  # fmt: skip
        num = (
            counts.get("WARNING", 0)
            if metric_id == "qc_warning_rate"
            else counts.get("INVALID", 0) + counts.get("EXCLUDED", 0)
        )
        v = _pct(num, total)
        sub = _sub_pct(num, total, v)
        if metric_id == "qc_failed_rate":
            sub = (
                f"(({counts.get('INVALID', 0):,} + {counts.get('EXCLUDED', 0):,}) / {total:,}) × 100 = {v:.10g}%"
                if v is not None
                else sub
            )
        return MetricResult(
            metric_id,
            v,
            "%",
            scope,
            numerator=num,
            denominator=total,
            substitution=sub,
            details=dict(counts),
        )
    if metric_id == "high_absorbance_rate":
        thr = cfg.high_ab_threshold
        if counts is not None:  # precomputed (historical) counts {"above": n, "total": n}
            num, den = counts["above"], counts["total"]
        else:
            with (
                warnings.catch_warnings()
            ):  # all-missing rows are expected; they leave the denominator
                warnings.simplefilter("ignore", RuntimeWarning)
                mx = np.nanmax(np.where(np.isfinite(Y), Y, np.nan), axis=1)
            has = np.isfinite(mx)
            num, den = int((mx[has] > thr).sum()), int(has.sum())
        v = _pct(num, den)
        return MetricResult(
            metric_id, v, "%", scope, num, den, _sub_pct(num, den, v), {"threshold_AU": thr}
        )
    if metric_id in ("missing_spectra_rate", "missing_point_rate"):
        bad = ~np.isfinite(Y)
        if metric_id == "missing_spectra_rate":
            num, den = int(bad.any(axis=1).sum()), int(Y.shape[0])
        else:
            num, den = int(bad.sum()), int(Y.size)
        v = _pct(num, den)
        return MetricResult(metric_id, v, "%", scope, num, den, _sub_pct(num, den, v))
    if metric_id in ("mean_absorbance", "max_absorbance"):
        ax = np.asarray(axis, float)
        lo, hi = window or (float(ax.min()), float(ax.max()))
        msk = (ax >= min(lo, hi)) & (ax <= max(lo, hi))
        sub = Y[:, msk]
        fin = sub[np.isfinite(sub)]
        det = {
            "window_cm1": f"{min(lo, hi):.1f}–{max(lo, hi):.1f}",
            "points_in_window": int(msk.sum()),
        }
        if fin.size == 0:
            return MetricResult(
                metric_id,
                None,
                "absorbance units",
                scope,
                substitution="no finite values in the window",
                details=det,
            )
        if metric_id == "mean_absorbance":
            s, n = float(fin.sum()), int(fin.size)
            v = s / n
            return MetricResult(
                metric_id,
                v,
                "absorbance units",
                scope,
                s,
                n,
                f"{s:,.6g} / {n:,} = {v:.6g} absorbance units",
                det,
            )
        v = float(fin.max())
        return MetricResult(
            metric_id,
            v,
            "absorbance units",
            scope,
            substitution=f"max over {fin.size:,} finite values = {v:.6g}",
            details=det,
        )
    if metric_id in ("snr_median", "baseline_drift_median"):
        _, _, m = qc_status(Y, axis, cfg)
        key = "snr" if metric_id == "snr_median" else "baseline_drift"
        vals = m[key][np.isfinite(m[key])]
        if not vals.size:
            return MetricResult(
                metric_id, None, d.units, scope, substitution="no spectrum has a defined value"
            )
        v = float(np.median(vals))
        det = {
            "spectra_used": int(vals.size),
            "p05": float(np.percentile(vals, 5)),
            "p95": float(np.percentile(vals, 95)),
        }
        if Y.shape[0] == 1 and metric_id == "snr_median":
            det.update(signal_AU=float(m["signal"][0]), noise_AU=float(m["noise_quiet"][0]))
            sub = f"{m['signal'][0]:.6g} / {m['noise_quiet'][0]:.6g} = {v:.6g}"
        else:
            sub = f"median of {vals.size:,} per-spectrum values = {v:.6g}"
        return MetricResult(
            metric_id,
            v,
            "ratio" if key == "snr" else "absorbance units",
            scope,
            substitution=sub,
            details=det,
        )
    if metric_id == "peak_preservation":
        raw = Y[0]
        proc = np.asarray(processed, dtype=np.float64)
        noise = float(spectrum_metrics(raw[None], np.asarray(axis, float))["noise_quiet"][0])
        pp = peak_preservation(raw, proc, noise, float(abs(axis[1] - axis[0])))
        v = _pct(pp["matched"], pp["n_peaks_raw"])
        return MetricResult(metric_id, v, "%", scope, pp["matched"], pp["n_peaks_raw"], _sub_pct(pp["matched"], pp["n_peaks_raw"], v),
                            {k: pp[k] for k in ("lost", "new", "lost_clear", "n_clear_raw", "max_shift_cm1")})  # fmt: skip
    if metric_id == "spectral_similarity":
        a, b = Y[0], np.asarray(other, dtype=np.float64).ravel()
        ok = np.isfinite(a) & np.isfinite(b)
        dot = float(np.dot(a[ok], b[ok]))
        den = float(np.linalg.norm(a[ok]) * np.linalg.norm(b[ok]))
        v = dot / den if den > 0 else None
        sub = (
            f"{dot:.6g} / {den:.6g} = {v:.6f}"
            if v is not None
            else "a spectrum has zero length: not defined"
        )
        return MetricResult(metric_id, v, "no unit", scope, dot, den, sub, {"shared_points": int(ok.sum())},
                            note="Similarity is not polymer confidence and not a probability.")  # fmt: skip
    if metric_id == "sample_completeness":
        if not expected:
            return MetricResult(metric_id, None, "%", scope, decoded, expected,
                                "no OPUS files are listed for this sample, so there is no expected inventory")  # fmt: skip
        v = _pct(decoded, expected)
        return MetricResult(
            metric_id, v, "%", scope, decoded, expected, _sub_pct(decoded, expected, v)
        )
    raise KeyError(metric_id)  # pragma: no cover


def explain(result: MetricResult) -> dict[str, str]:
    """Seven-part explanation built only from the definition and the computed result."""
    d = result.definition
    parts = {
        "What it measures": d.explanation,
        "Why it matters": d.why,
        "Formula": d.formula,
        "With these numbers": result.substitution or "(no substitution)",
        "Scope and source": f"{result.scope.label}: {result.scope.description}. Source: {result.scope.source}.",
        "Assumptions": " ".join(d.assumptions) or "None beyond the formula.",
        "Limitations": " ".join(d.limitations + ((result.note,) if result.note else ()))
        or "None recorded.",
    }
    if result.details:
        parts["Details"] = ", ".join(
            f"{k.replace('_', ' ')} = {_fmt(v)}" for k, v in result.details.items()
        )
    parts["Status"] = f"{d.status}; definition {d.version}"
    if not result.scope.representative and result.scope.kind == "LOCAL_SLICE":
        parts["Limitations"] += (
            " The 36-tile slice was chosen on purpose and is not a random sample of the project."
        )
    return parts


def _fmt(v):
    if isinstance(v, float):
        return f"{v:.6g}"
    if isinstance(v, int):
        return f"{v:,}"
    return str(v)


def definitions_table() -> list[dict]:
    return [
        {k: (", ".join(v) if isinstance(v, tuple) else v) for k, v in asdict(d).items()}
        for d in DEFINITIONS.values()
    ]
