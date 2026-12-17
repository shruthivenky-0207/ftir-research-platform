"""Deterministic intent routing: user question (only) -> ordered list of allowlisted tool calls.

The router never reads metadata, file names or retrieved documents, so text inside data cannot steer it.
Guards for unsupported scientific claims (polymer identity, particle counts, contamination, concentration,
confidence/probability) run first.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

MAX_QUESTION = 500
SAMPLE_ID = re.compile(r"\b(\d{6})\b")


@dataclass
class Plan:
    intent: str
    calls: list[tuple[str, dict]] = field(default_factory=list)


def _scope(q: str) -> str:
    if re.search(r"\b(whole|entire|all|full|total|project|dataset|data set|overall|silver)\b", q):
        return "full"
    if re.search(r"\b(slice|local|dashboard|36)\b", q):
        return "slice"
    if re.search(r"\b(sample)\b", q) and not re.search(r"\b(tile|pixel|this spectrum)\b", q):
        return "sample"
    return "tile"


METRIC_WORDS = [  # first match wins
    (r"warn|caution", "qc_warning_rate"), (r"fail|not usable|unusable|invalid|excluded", "qc_failed_rate"),
    (r"high.?absorb|very strong|above 2", "high_absorbance_rate"), (r"missing point|data point", "missing_point_rate"),
    (r"missing|nan|broken", "missing_spectra_rate"), (r"complete", "sample_completeness"),
    (r"snr|signal.to.noise|noise", "snr_median"), (r"drift", "baseline_drift_median"),
    (r"similar", "spectral_similarity"), (r"peak", "peak_preservation"), (r"mean absorb|average absorb", "mean_absorbance"),
    (r"eligible|ready", "qc_eligible_count"),
]  # fmt: skip

POLYMERS = r"(pet|pe|pp|ps|pvc|pa|pmma|pc|pu|polyethylene|polypropylene|polystyrene|polyester|nylon|polyamide|teflon|ptfe)"


def route(question: str, last_metric: str | None = None) -> Plan:
    q = " " + re.sub(r"\s+", " ", question.lower().strip())[:MAX_QUESTION] + " "
    sid = SAMPLE_ID.search(q)
    skey = sid.group(1) if sid else None

    # ---- unsupported claims first
    if re.search(r"particle", q) and re.search(r"how many|count|number|size|how big|area", q):
        return Plan(
            "unsupported_particles", [("get_scientific_limitations", {"topic": "particles"})]
        )
    if re.search(r"contaminat|polluted|pollution|is (it|this) (safe|clean)", q):
        return Plan(
            "unsupported_contamination",
            [("get_scientific_limitations", {"topic": "contamination"})],
        )
    if re.search(r"concentration|how much plastic|abundance|mass of|amount of plastic", q):
        return Plan(
            "unsupported_concentration",
            [("get_scientific_limitations", {"topic": "concentration"})],
        )
    if re.search(r"probab|confiden|how sure|likelihood|certain", q):
        return Plan(
            "unsupported_probability", [("get_scientific_limitations", {"topic": "probability"})]
        )
    if re.search(r"(what|which) (kind of |type of )?(polymer|plastic|material)|identify (the |this )?(polymer|plastic|material|it|this)|identification|"
                 rf"\bis (this|it) (a |an )?{POLYMERS}\b|polymer", q):  # fmt: skip
        return Plan(
            "polymer_identification", [("get_scientific_limitations", {"topic": "polymer"})]
        )

    # ---- Phase 6C investigation intents (before the generic ones)
    if re.search(r"(five|5|top|most) .{0,25}anomal|anomalous pixels|list .{0,10}anomal", q):
        n = re.search(r"\b(\d{1,2})\b", q)
        return Plan(
            "top_anomalies", [("top_anomalies", {"n": min(25, int(n.group(1))) if n else 5})]
        )
    if re.search(r"(region|band|wavenumber)s? .{0,40}contribut|contribut.{0,40}(anomal|score)", q):
        return Plan("anomaly_regions", [("explain_anomaly", {})])
    if re.search(r"neighbo", q):
        return Plan("neighbours", [("neighbour_comparison", {})])
    if re.search(r"\broi\b|region of interest|selected region|this region", q):
        return Plan("roi", [("roi_vs_tile", {})])
    if re.search(r"smooth", q):
        return Plan("smoothing", [("smoothing_effect", {})])
    if re.search(
        r"(preserve|keeps?|retain).{0,20}peaks?.{0,20}(better|best|most)|(best|better).{0,40}(preprocessing|configuration|config|settings)",
        q,
    ):
        return Plan("best_preprocessing", [("best_preprocessing", {})])
    if re.search(r"threshold", q) and re.search(r"exclud|remove|flag|how many|lose|affect", q):
        t = re.search(r"(\d+(?:\.\d+)?)", q)
        val = float(t.group(1)) if t and 0.5 <= float(t.group(1)) <= 6 else None
        return Plan(
            "threshold_impact",
            [("threshold_impact", {"threshold": val} if val is not None else {})],
        )
    if re.search(r"unusual|anomal|outlier|odd|strange|weird|stand out", q):
        return Plan("anomaly", [("explain_anomaly", {})])

    # ---- specific intents
    if "261005" in q or re.search(r"restricted|excluded from gold", q):
        return Plan("sample_261005", [("get_scientific_limitations", {"topic": "sample_261005"}),
                                      ("get_sample_metadata", {"sample_key": "261005"})])  # fmt: skip
    if re.search(
        r"(what|which).{0,30}(lab|laboratory|we).{0,20}(verify|check|confirm|do|decide)|next step|to do next",
        q,
    ):
        return Plan("next_steps", [("get_scientific_limitations", {"topic": "next_steps"})])
    if re.search(r"limitation|caveat|what can(not|'t) (we )?conclude|what conclusions", q):
        return Plan("limitations", [("get_scientific_limitations", {"topic": "general"})])
    if re.search(r"export|download|save (this|the)", q):
        return Plan("export", [("describe_export", {})])
    if re.search(r"incomplete|missing data|data is missing|missing (files|tiles)|which samples", q):
        return Plan("incomplete", [("find_related_samples", {"criterion": "incomplete"})])
    if re.search(
        r"numbers? in (this|the) sample|sample (id|identifier|number|name|code)|what does .{0,20}\b(id|identifier|name)\b mean",
        q,
    ):
        return Plan("sample_id", [("explain_sample_id", {"sample_key": skey} if skey else {})])
    if re.search(
        r"(most|highest|worst|largest).{0,30}(warning|flag|qc|quality|problem)|worst.quality|which tile",
        q,
    ):
        return Plan(
            "rank_tiles",
            [("rank_tiles", {"by": "WARNING", **({"sample_key": skey} if skey else {})})],
        )
    if re.search(
        r"(what does|explain|meaning of|how (is|was) .{0,30}calculated|mean\b).{0,40}(percent|%|rate|metric|calculation|number|figure)",
        q,
    ):
        mid = (
            next((m for pat, m in METRIC_WORDS if re.search(pat, q)), None)
            or last_metric
            or "qc_warning_rate"
        )
        return Plan(
            "explain_metric",
            [
                (
                    "explain_metric",
                    {
                        "metric_id": mid,
                        "scope": _scope(q) if mid != "sample_completeness" else "sample",
                    },
                )
            ],
        )
    if re.search(r"why .{0,40}(flag|warn|fail|status|marked|rejected)", q):
        return Plan("pixel_flags", [("get_qc_flags", {})])
    if re.search(r"unusual|odd|strange|weird|anomal|outlier|look different|stand out", q):
        return Plan("unusual", [("unusual", {})])
    if re.search(r"compare|difference between|versus|\bvs\b", q) and not re.search(
        r"baseline|preprocess|cleaning", q
    ):
        return Plan("compare", [("compare_spectra", {})])
    if re.search(
        r"baseline|background removal|after (cleaning|correction|preprocessing|processing)|what changed",
        q,
    ):
        return Plan("preprocessing_effect", [("compare_preprocessing", {})])
    if re.search(
        r"configuration|config\b|which (preprocessing|processing)|processing history|how was .{0,20}processed",
        q,
    ):
        return Plan("processing_config", [("get_processing_history", {})])
    if re.search(r"where did .{0,30}(come|originate)|origin|provenance|lineage|trace|source of", q):
        if re.search(r"sample", q) and not re.search(r"spectrum|pixel|tile", q):
            return Plan(
                "sample_origin", [("get_sample_metadata", {"sample_key": skey} if skey else {})]
            )
        return Plan("provenance", [("get_data_provenance", {})])
    if re.search(
        r"fail|bad spectra|how many .{0,20}(invalid|rejected|unusable|flagged)|quality (check|summary)|qc summary",
        q,
    ):
        return Plan(
            "qc_failed",
            [
                (
                    "get_qc_summary",
                    {"scope": s if (s := _scope(q)) in ("tile", "slice", "full") else "tile"},
                )
            ],
        )
    if re.search(
        r"how many spectra|number of spectra|spectra (are )?available|spectrum count|how much data",
        q,
    ):
        calls = [("calculate_metric", {"metric_id": "spectrum_count", "scope": "tile"}),
                 ("calculate_metric", {"metric_id": "spectrum_count", "scope": "slice"}),
                 ("calculate_metric", {"metric_id": "spectrum_count", "scope": "full"})]  # fmt: skip
        return Plan("spectrum_count", calls)
    if re.search(
        r"absorbance range|range of (the )?absorbance|(min|max)(imum)? absorbance|how strong", q
    ):
        return Plan("absorbance_range", [("calculate_metric", {"metric_id": "max_absorbance", "scope": "tile"}),
                                         ("calculate_metric", {"metric_id": "mean_absorbance", "scope": "tile"}),
                                         ("get_spectrum", {"kind": "pixel"})])  # fmt: skip
    if re.search(r"average|mean spectrum|typical spectrum", q):
        return Plan("average_spectrum", [("get_spectrum", {"kind": "mean"})])
    if re.search(r"which tiles|tiles? (belong|in|of)|list .{0,10}tiles", q):
        return Plan("tiles", [("list_sample_tiles", {"sample_key": skey} if skey else {})])
    if re.search(r"high.?absorb|very strong", q):
        return Plan("high_absorbance", [("calculate_metric", {"metric_id": "high_absorbance_rate", "scope": "tile"}),
                                        ("calculate_metric", {"metric_id": "high_absorbance_rate", "scope": "full"})])  # fmt: skip
    if re.search(r"snr|signal.to.noise|noise", q):
        return Plan(
            "snr",
            [
                (
                    "calculate_metric",
                    {
                        "metric_id": "snr_median",
                        "scope": _scope(q) if _scope(q) == "pixel" else "tile",
                    },
                )
            ],
        )
    if re.search(r"drift", q):
        return Plan(
            "drift", [("calculate_metric", {"metric_id": "baseline_drift_median", "scope": "tile"})]
        )
    if re.search(r"this pixel|this spectrum|selected pixel", q):
        return Plan("pixel", [("get_spectrum", {"kind": "pixel"})])
    if re.search(r"\bsample\b|measurements? (are )?available|^ what is this\??\s*$", q):
        return Plan("sample", [("get_sample_metadata", {"sample_key": skey} if skey else {})])
    return Plan("document_search", [("search_local_reports", {"query": question[:MAX_QUESTION]})])
