"""Phase 6C copilot tools: anomalies, neighbourhoods, ROI, preprocessing configurations, QC threshold impact.

Same contract as tool_registry: validated inputs, local computation through the dashboard's own modules, Evidence out.
"""

from __future__ import annotations

import numpy as np
from intelligence import anomaly as A
from intelligence import calculation_engine as E
from intelligence import hyperspectral as H
from intelligence import preprocessing_sandbox as P
from intelligence.evidence_builder import Evidence

from ftir_platform.gold.configuration import QCConfig

BASE_CODES = {"AsLS": "asls", "Rubber-band": "rubberband", "None": "none"}
NORM_CODES = {"L2": "l2", "SNV": "snv", "None": "none"}
SCORE_CAVEAT = "Anomaly scores measure difference from this tile's population; they are not probabilities, not identifications and not evidence of microplastics."


def config_from_processing(proc: dict, name: str = "active"):
    return P.make_config(name, BASE_CODES.get(proc.get("baseline", "AsLS"), "asls"), proc.get("lam", 1e6), proc.get("p", 0.001),
                         proc.get("smoothing", "none"), proc.get("window", 7), proc.get("polyorder", 2),
                         NORM_CODES.get(proc.get("normalization", "L2"), "l2"))  # fmt: skip


def _ctx_anomaly(tc, s, tid, method):
    c = tc.ctx
    return E.anomaly_for(
        s, tid, method, k=c.anomaly_k, size=c.neighbourhood, threshold=c.anomaly_threshold
    )


def explain_anomaly(tc, _set, _pixel, _scope_for) -> Evidence:
    s, tid = _set(tc)
    i, row, col = _pixel(tc, s, None, None)
    rows, best = [], None
    for m in A.METHODS:
        R = _ctx_anomaly(tc, s, tid, m)
        if not np.isfinite(R.scores[i]):
            rows.append(
                {
                    "Method": A.METHODS[m],
                    "Score": "not scored",
                    "Robust z": "–",
                    "Rank": "–",
                    "Flagged": "–",
                }
            )
            continue
        order = R.ranking()
        rank = int(np.where(order == i)[0][0]) + 1
        rows.append({"Method": A.METHODS[m], "Score": f"{R.scores[i]:.4f}", "Robust z": f"{R.robust_z[i]:.2f}",
                     "Rank": f"{rank} of {len(order)}", "Flagged": "yes" if R.flagged[i] else "no"})  # fmt: skip
        if m == tc.ctx.anomaly_method:
            best = (R, rank, len(order))
    if best is None:
        raise ValueError("pixel not scored by the active method")
    R, rank, n = best
    bands = A.band_contributions(R, i, s.axis)[:3]
    sc = _scope_for(tc, tid, s)
    n_flag = sum(1 for r in rows if r["Flagged"] == "yes")
    ans = (f"Row {row} · Column {col} has a **{A.METHODS[R.method].lower()} score of {R.scores[i]:.4f}** (robust z {R.robust_z[i]:.2f}; "
           f"rank {rank} of {n} in {sc.label}); it is flagged by **{n_flag} of 3** methods at robust z > {R.params['threshold']:g}. "
           "The largest contributions come from " + "; ".join(f"**{b['band_cm1']} cm⁻¹** ({b['name']}, {b['share_pct']:.1f}% of the squared deviation, peak at {b['peak_at_cm1']:,.1f} cm⁻¹)" for b in bands) + ".")  # fmt: skip
    return Evidence("explain_anomaly", "ok", ans, scope=f"{sc.label}: all complete spectra of the tile (same file, same axis)",
                    calculation="robust: RMS of (y − median)/(1.4826·MAD) per wavenumber; PCA: RMS residual ÷ tile median RMS residual; "
                                "spatial: RMS of (y − neighbour median)/(1.4826·MAD); flag: robust z of score > threshold",
                    units="score: dimensionless (1 ≈ typical pixel)", method=f"Anomaly methods v1 (k = {tc.ctx.anomaly_k}, window {tc.ctx.neighbourhood}×{tc.ctx.neighbourhood})",
                    sources=[sc.source, "dashboard/intelligence/anomaly.py"], rows=rows + [{"Method": f"band {b['band_cm1']} ({b['name']})",
                    "Score": f"{b['share_pct']:.2f}% of deviation", "Robust z": "", "Rank": "", "Flagged": ""} for b in bands],
                    caveats=[SCORE_CAVEAT, "Band names are conventional infrared assignments for orientation only."],
                    actions=[{"type": "open_page", "page": "anomaly", "label": "Open the anomaly evidence"}],
                    follow_ups=["How does it differ from its neighbors?", "What changed after baseline correction?"])  # fmt: skip


def top_anomalies(tc, _set, _scope_for, n: int = 5) -> Evidence:
    s, tid = _set(tc)
    R = _ctx_anomaly(tc, s, tid, tc.ctx.anomaly_method)
    order = R.ranking()[:n]
    sc = _scope_for(tc, tid, s)
    rows = [{"Rank": k + 1, "Pixel": f"Row {int(s.meta.pixel_row[i])} · Column {int(s.meta.pixel_col[i])}", "Score": f"{R.scores[i]:.4f}",
             "Robust z": f"{R.robust_z[i]:.2f}", "Flagged": "yes" if R.flagged[i] else "no",
             "Spectrum id": str(s.meta.spectrum_id.iloc[i]) if "spectrum_id" in s.meta else str(i)} for k, i in enumerate(order)]  # fmt: skip
    ans = (f"The {len(order)} most anomalous pixels in {sc.label} by **{A.METHODS[R.method].lower()}** are "
           + ", ".join(f"**{r['Pixel']}** ({r['Score']})" for r in rows)
           + f". {int(R.flagged.sum())} of {int(np.isfinite(R.scores).sum())} scored pixels exceed robust z {R.params['threshold']:g}.")  # fmt: skip
    acts = [{"type": "open_pixel", "tile_id": tid, "row": int(s.meta.pixel_row[i]), "col": int(s.meta.pixel_col[i]),
             "label": f"Open {rows[k]['Pixel']}"} for k, i in enumerate(order[:3])] if not tid.startswith("upload:") else []  # fmt: skip
    return Evidence("top_anomalies", "ok", ans, scope=sc.label, calculation="ranking = score descending, ties by pixel index",
                    method=A.METHODS[R.method], sources=[sc.source], rows=rows, actions=acts, caveats=[SCORE_CAVEAT],
                    follow_ups=["Why is this pixel unusual?", "What spectral regions contribute to the anomaly?"])  # fmt: skip


def neighbour_comparison(tc, _set, _pixel, _scope_for) -> Evidence:
    s, tid = _set(tc)
    i, row, col = _pixel(tc, s, None, None)
    rows = []
    for size in (3, 5, 7):
        nb, missing = H.neighbourhood(s, row, col, size)
        c = H.compare_to_group(s, i, nb)
        if c["defined"]:
            rows.append({"Window": f"{size}×{size}", "Neighbours used": c["n_reference"], "Outside / unmeasured": missing,
                         "RMS difference": f"{c['rms_diff']:.4f}", "Largest difference": f"{c['max_abs_diff']:+.4f}",
                         "at cm⁻¹": f"{c['max_at_cm1']:,.1f}", "Cosine": f"{c['cosine']:.4f}"})  # fmt: skip
    if not rows:
        raise ValueError("no complete neighbours")
    w = f"{tc.ctx.neighbourhood}×{tc.ctx.neighbourhood}"
    r0 = next((r for r in rows if r["Window"] == w), rows[0])
    unit = s.y_label.split(" (")[0].lower()
    ans = (f"Against the median of its {r0['Neighbours used']} measured neighbours ({r0['Window']} window), Row {row} · Column {col} "
           f"differs by an RMS of **{r0['RMS difference']}** {unit} units; the largest difference is **{r0['Largest difference']}** at "
           f"**{r0['at cm⁻¹']} cm⁻¹**, and the shape similarity (cosine) is {r0['Cosine']}. The table repeats this for 3×3, 5×5 and 7×7.")  # fmt: skip
    sc = _scope_for(tc, tid, s)
    return Evidence("neighbour_comparison", "ok", ans, scope=f"{sc.label}, measured neighbours only (edges use fewer)",
                    calculation="difference = pixel − point-wise median of neighbours; RMS = sqrt(mean(difference²))",
                    units=s.y_label, method="dashboard/intelligence/hyperspectral.py neighbourhood + compare_to_group",
                    sources=[sc.source], rows=rows,
                    caveats=["Neighbouring pixels can belong to different materials; a large difference is a measurement contrast, not an identification."],
                    actions=[{"type": "open_page", "page": "spatial", "label": "Open the neighbourhood view"}])  # fmt: skip


def roi_vs_tile(tc, _set, _scope_for) -> Evidence:
    s, tid = _set(tc)
    if tc.ctx.roi is None:
        raise ValueError("no ROI")
    idx, roi, unmeasured = H.roi_indices(s, H.ROI(*tc.ctx.roi))
    cfg = tc.ctx.qc_config
    g = H.group_stats(s, idx, cfg)
    t = H.group_stats(s, np.arange(s.n), cfg)
    if "mean" not in g:
        raise ValueError("ROI has no complete spectra")
    d = g["mean"] - t["mean"]
    j = int(np.argmax(np.abs(d)))
    gq, tq = g.get("qc", {}), t.get("qc", {})
    wr_g = 100 * gq.get("WARNING", 0) / max(sum(gq.values()), 1) if gq else float("nan")
    wr_t = 100 * tq.get("WARNING", 0) / max(sum(tq.values()), 1) if tq else float("nan")
    rows = [{"Statistic": "complete spectra", "ROI": g["n_complete"], "Whole tile": t["n_complete"]},
            {"Statistic": "mean value", "ROI": f"{g['mean_abs']:.4f}", "Whole tile": f"{t['mean_abs']:.4f}"},
            {"Statistic": "maximum value", "ROI": f"{g['max_val']:.4f}", "Whole tile": f"{t['max_val']:.4f}"},
            {"Statistic": "median point-wise SD", "ROI": f"{g['median_std']:.4f}", "Whole tile": f"{t['median_std']:.4f}"},
            {"Statistic": "caution rate (%)", "ROI": f"{wr_g:.2f}", "Whole tile": f"{wr_t:.2f}"}]  # fmt: skip
    sc = _scope_for(tc, tid, s)
    ans = (f"The ROI ({roi.label}; {g['n_complete']} complete spectra, {unmeasured} unmeasured positions) has a mean value of "
           f"**{g['mean_abs']:.4f}** versus **{t['mean_abs']:.4f}** for the whole tile ({t['n_complete']} spectra). Their mean spectra differ "
           f"most at **{s.axis[j]:,.1f} cm⁻¹** ({d[j]:+.4f}). Caution rate (active QC rules): {wr_g:.2f}% in the ROI vs {wr_t:.2f}% in the tile.")  # fmt: skip
    return Evidence("roi_vs_tile", "ok", ans, scope=f"{sc.label}: ROI vs all pixels of the same tile",
                    calculation="means over complete spectra and all points; caution rate = WARNING / spectra × 100",
                    units=s.y_label, method="hyperspectral.roi_indices + group_stats", sources=[sc.source], rows=rows,
                    caveats=["The ROI includes the tile in the whole-tile figures (not independent samples)."])  # fmt: skip


def smoothing_effect(tc, _set, _pixel) -> Evidence:
    s, tid = _set(tc)
    i, row, col = _pixel(tc, s, None, None)
    y = np.asarray(s.spectra[i], dtype=np.float64)
    proc = dict(tc.ctx.processing)
    with_sm = {**proc, "smoothing": "savgol"} if proc.get("smoothing") != "savgol" else proc
    without = {**proc, "smoothing": "none"}
    ra = P.run(y, s.axis, config_from_processing(without, "without smoothing"))
    rb = P.run(y, s.axis, config_from_processing(with_sm, "with smoothing"))
    pa, pb = ra.preservation, rb.preservation
    rows = [{"Configuration": n, "Window": w, "Peaks kept": f"{p['matched']} of {p['n_peaks_raw']}", "Clear peaks lost": f"{p['lost_clear']} of {p['n_clear_raw']}",
             "Largest shift (cm⁻¹)": f"{p['max_shift_cm1']:.2f}", "Median rel. height change": f"{p['median_rel_prom_change']:.4f}"}
            for n, w, p in (("without smoothing", "–", pa), ("with Savitzky–Golay", f"{with_sm.get('window')} pts, order {with_sm.get('polyorder')}", pb))]  # fmt: skip
    lost_extra = pb["lost_clear"] - pa["lost_clear"]
    ans = (f"For Row {row} · Column {col}, adding Savitzky–Golay smoothing (window {with_sm.get('window')} points, order "
           f"{with_sm.get('polyorder')}) to the active settings changes clear peaks lost from **{pa['lost_clear']}** to **{pb['lost_clear']}** "
           f"(of {pa['n_clear_raw']}) and the largest peak shift from {pa['max_shift_cm1']:.2f} to {pb['max_shift_cm1']:.2f} cm⁻¹. "
           + ("So yes: smoothing removed clear peaks under this rule." if lost_extra > 0 else "Under this rule smoothing did not remove additional clear peaks."))  # fmt: skip
    return Evidence("smoothing_effect", "ok", ans, scope="One spectrum, live sandbox computation",
                    calculation="peak preservation: peaks with prominence ≥ max(5·noise, 2% range) matched within ±2 points",
                    method="ftir_platform.gold.preprocessing.peak_preservation", sources=["Phase 4 Gold algorithms (local)"], rows=rows,
                    caveats=[P.EXPERIMENTAL, "'Important' is defined here as 'clear' peaks (prominence ≥ twice the detection threshold)."],
                    actions=[{"type": "open_page", "page": "preprocessing", "label": "Open the preprocessing sandbox"}])  # fmt: skip


def best_preprocessing(tc, _set, _pixel, metric: str = "clear_peaks_lost") -> Evidence:
    s, tid = _set(tc)
    i, row, col = _pixel(tc, s, None, None)
    y = np.asarray(s.spectra[i], dtype=np.float64)
    cands = [config_from_processing(tc.ctx.processing, "your active settings"),
             P.make_config("Trial Gold C_asls_l2", "asls", 1e6, 0.001, "none", 7, 2, "l2"),
             P.make_config("Rubber band + L2", "rubberband", 1e6, 0.001, "none", 7, 2, "l2"),
             P.make_config("AsLS + SG(11,3) + L2", "asls", 1e6, 0.001, "savgol", 11, 3, "l2"),
             P.make_config("Rubber band + SNV", "rubberband", 1e6, 0.001, "none", 7, 2, "snv")]  # fmt: skip
    comp = P.compare_configs(y, s.axis, cands, metric)
    best = comp[0]
    ans = (f"Under the metric **{P.RANK_METRICS[metric][0].lower()}**, **{best['name']}** (config {best['config_id']}) preserves peaks best "
           f"for Row {row} · Column {col}: {best['kept']} of {best['peaks_raw']} peaks kept, {best['clear_lost']} of {best['clear_total']} "
           f"clear peaks lost, largest shift {best['max_shift_cm1']:.2f} cm⁻¹. This ranks one spectrum only; it is not a laboratory approval.")  # fmt: skip
    rows = [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()} for r in comp]
    return Evidence("best_preprocessing", "ok", ans, scope="One spectrum, five candidate configurations",
                    calculation="rank by the chosen metric, then secondary metrics, then config id", method="preprocessing_sandbox.compare_configs",
                    sources=["Phase 4 Gold algorithms (local)"], rows=rows,
                    caveats=[P.EXPERIMENTAL, "The method choice depends on lab decisions Q1 (water band) and Q2 (filter edge), not only peak preservation."])  # fmt: skip


def threshold_impact(tc, _set, threshold: float | None = None) -> Evidence:
    thr = float(threshold if threshold is not None else tc.ctx.high_ab)
    base = QCConfig()
    cfg = QCConfig(
        high_ab_threshold=thr,
        negative_ab_threshold=tc.ctx.negative_ab,
        broadband_frac=tc.ctx.broadband_frac,
    )
    rows = []
    s, tid = _set(tc)
    for label, cf in ((f"default {base.high_ab_threshold:g}", base), (f"asked {thr:g}", cfg)):
        st, _, _ = E.classify_set(s, cf) if tid.startswith("upload:") else E.tile_qc(tid, cf)
        c = E.status_counts(st)
        rows.append(
            {
                "Scope": "selected tile",
                "Threshold": label,
                **c,
                "Not usable (excluded+invalid)": c["EXCLUDED"] + c["INVALID"],
            }
        )
    full_default = E.population_tile_qc(base)
    if len(full_default):
        c = {k: int(full_default[k].sum()) for k in ("ELIGIBLE", "WARNING", "EXCLUDED", "INVALID")}
        rows.append({"Scope": "full Silver (2,985 tiles)", "Threshold": f"default {base.high_ab_threshold:g}", **c,
                     "Not usable (excluded+invalid)": c["EXCLUDED"] + c["INVALID"]})  # fmt: skip
        above, total = E.population_above(thr)
        above_d, _ = E.population_above(base.high_ab_threshold)
    tile_new = rows[1]
    ans = (f"With the high-absorbance threshold at **{thr:g}** (other rules: below-zero {cfg.negative_ab_threshold:g}, opaque share "
           f"{cfg.broadband_frac:g}), the selected tile would have **{tile_new['Not usable (excluded+invalid)']:,}** of "
           f"{sum(tile_new[k] for k in ('ELIGIBLE', 'WARNING', 'EXCLUDED', 'INVALID')):,} spectra excluded or invalid and "
           f"**{tile_new['WARNING']:,}** flagged for caution (recomputed exactly from the tile's spectra)")  # fmt: skip
    if len(full_default):
        ans += (f". Across the full Silver dataset, **{above:,} of {total:,}** spectra have a maximum absorbance above {thr:g} "
                f"(at {base.high_ab_threshold:g}: {above_d:,}); full-dataset excluded counts are exact only at {base.high_ab_threshold:g} "
                f"({rows[-1]['Not usable (excluded+invalid)']:,}), because the opaque-spot metric was stored for that threshold")  # fmt: skip
    ans += ". Spectra above the threshold are only *excluded* when most of the curve is above it (opaque); otherwise they are warned, not removed."
    return Evidence("threshold_impact", "ok", ans, scope="Selected tile and full Silver dataset (separate rows, never combined)",
                    calculation="classify() re-applied with the asked threshold to stored per-spectrum metrics",
                    method="ftir_platform.gold.spectral_qc.classify", sources=[E.PROFILE_SOURCE], rows=rows,
                    caveats=["Thresholds are not laboratory-approved (lab question Q3).", "Nothing is deleted; statuses only guide analysis."])  # fmt: skip
