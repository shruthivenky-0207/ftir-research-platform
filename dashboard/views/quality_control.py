import numpy as np
import pandas as pd
import streamlit as st
from components.charts import (
    donut_figure,
    gauge_figure,
    histogram_figure,
    sankey_figure,
    spectrum_figure,
    treemap_figure,
    violin_figure,
)
from components.explainable_metric import metric_cards
from components.linked_selection import open_tile, update_context
from components.metrics import EXPLORATORY_WARNING, provenance_badge
from components.theme import FLAG_LABELS, STATUS_COLORS, STATUS_LABELS, intro, pixel_name
from data import local_loader as L
from intelligence import calculation_engine as E
from intelligence.metric_registry import compute

from ftir_platform.gold.configuration import QCConfig
from ftir_platform.gold.spectral_qc import classify, spectrum_metrics


@st.cache_data(
    show_spinner="Loading the quality numbers for every spectrum (stored on this computer)..."
)
def _population():
    return L.population_qc(("ab_max",))


def explore_thresholds(spectra, axis, high_ab: float, negative: float, broadband_frac: float):
    """Exploratory, in-memory classification. Never writes anything."""
    cfg = QCConfig(
        high_ab_threshold=high_ab, negative_ab_threshold=negative, broadband_frac=broadband_frac
    )
    m = spectrum_metrics(np.asarray(spectra), axis, high_ab=high_ab)
    status, flags = classify(m, cfg)
    return status, flags, m


def _zones(high: float):
    return [
        (-0.5, 1.0, "#4f7a28", "comfortable"),
        (1.0, high, "#c98a1b", "strong"),
        (high, 7.0, "#b42318", "very strong"),
    ]


def render(s, ctx):
    st.header("Spectral Quality")
    intro("Automatic rules sort every spectrum into four groups: <b>ready for analysis</b>, <b>usable with caution</b>, "
          "<b>set aside</b> (the spot is too opaque) and <b>unusable</b> (no real signal). Nothing is ever deleted; the "
          "groups only guide what gets analysed. Part A covers the whole project; part B lets you try different limits on the current selection.")  # fmt: skip
    provenance_badge(s)

    st.subheader("A · The whole project: all 3,056,640 spectra")
    summ = L.profile_summary()
    if summ:
        sc = {STATUS_LABELS[k]: v for k, v in summ["status_counts"].items()}
        total = summ["n_spectra"]
        ha = summ["high_absorbance"]
        fs = E.full_silver_scope()
        full = {k: int(v) for k, v in summ["status_counts"].items()}
        metric_cards([(compute("spectrum_count", fs, counts=full), "every pixel of every decoded tile", "#1f6f8b"),
                      (compute("qc_eligible_count", fs, counts=full), f"{100 * sc.get('Ready for analysis', 0) / total:.1f}% ready", STATUS_COLORS["Ready for analysis"]),
                      (compute("qc_warning_rate", fs, counts=full), "usable with caution", STATUS_COLORS["Usable with caution"]),
                      (compute("qc_failed_rate", fs, counts=full), "opaque spots and dead pixels", STATUS_COLORS["Unusable (no real signal)"])])  # fmt: skip
        g1, g2 = st.columns([0.9, 1.4])
        g1.plotly_chart(
            gauge_figure(100 * sc.get("Ready for analysis", 0) / total, "Share ready for analysis"),
            width="stretch",
        )
        nodes = (
            ["All spectra"]
            + [k.split("_", 1)[-1].replace("_", " ") for k in summ["status_by_sample"]]
            + list(STATUS_COLORS)
        )
        colours = ["#1f6f8b", "#6d4c9f", "#2a8c82"] + list(STATUS_COLORS.values())
        links = []
        for si, (_smp, counts) in enumerate(summ["status_by_sample"].items(), start=1):
            links.append((0, si, sum(counts.values())))
            for code, v in counts.items():
                if v:
                    links.append(
                        (
                            si,
                            1
                            + len(summ["status_by_sample"])
                            + list(STATUS_COLORS).index(STATUS_LABELS[code]),
                            v,
                        )
                    )
        g2.plotly_chart(
            sankey_figure(
                nodes,
                links,
                "How the spectra flow into quality groups, per sample",
                colours,
                height=330,
            ),
            width="stretch",
        )
        reasons = {FLAG_LABELS.get(k, k): v for k, v in summ["gold_flag_counts"].items()}
        t1, t2 = st.columns([1.2, 1])
        t1.plotly_chart(
            treemap_figure(
                reasons, "Why spectra were flagged (one spectrum can have several reasons)"
            ),
            width="stretch",
        )
        if ctx["sources"].get("qc_population"):
            pop = _population()
            t2.plotly_chart(histogram_figure(pop.ab_max, "Strongest absorbance in each spectrum, whole project",
                                             "strongest absorbance (absorbance units)", log_y=True, zones=_zones(2.5),
                                             thresholds=[(2.5, "current limit 2.5")]), width="stretch")  # fmt: skip
        st.caption(f"{ha['spectra_ab_max_gt_2_5']:,} spectra ({100 * ha['share']:.1f}%) have an absorbance peak above 2.5. This "
                   "6.6% is a whole-project figure measured earlier; individual tiles differ a lot. The small bar near 6 is "
                   "201 dead camera pixels that store a placeholder value of 6.")  # fmt: skip

    st.subheader("A2 · Which tiles carry the most warnings? (all 2,985 tiles, default rules)")
    rank = E.population_tile_qc()
    if len(rank):
        local = set(ctx["index"].source_sha256) if ctx.get("kind") == "pilot" else set()
        top = (
            rank.assign(failed=rank.INVALID + rank.EXCLUDED)
            .sort_values(["WARNING", "source_sha256"], ascending=[False, True])
            .head(10)
        )
        show = pd.DataFrame({"Tile": top.tile_file, "Sample": top.sample_folder.str.split("_").str[0], "Warnings": top.WARNING,
                             "Warning rate (%)": top.warning_rate_pct.round(3), "Not usable": top.failed,
                             "Very strong bands": top.HIGH_AB_BANDS, "Below-zero dips": top.NEGATIVE_AB,
                             "On this computer": ["yes" if x in local else "no" for x in top.source_sha256]})  # fmt: skip
        st.dataframe(show, hide_index=True, width="stretch")
        st.caption("Warning rate = warnings ÷ 1,024 pixels × 100, re-computed with the project rules from the stored Phase 4 "
                   "per-spectrum metrics (these reproduce the published totals exactly). A high count describes measurement "
                   "conditions, not contamination or particle numbers.")  # fmt: skip
        openable = [
            (r.source_sha256, r.tile_file) for r in top.itertuples() if r.source_sha256 in local
        ]
        if openable:
            cols = st.columns(min(len(openable), 4))
            for col, (sha, name) in zip(cols, openable[:4], strict=False):
                col.button(
                    f"Open {name}", key=f"qc_open_{sha[:8]}", on_click=open_tile, args=(sha,)
                )

    st.subheader("B · Try your own limits on this selection")
    st.warning(EXPLORATORY_WARNING, icon="⚠️")
    if s.value_kind != "absorbance":
        st.info(f"These checks work on absorbance; this selection shows {s.y_label.lower()}.")
        return
    c1, c2, c3 = st.columns(3)
    hi = c1.slider("'Very strong absorbance' starts at", 1.0, 4.0, 2.5, 0.1)
    neg = c2.slider("'Dips below zero' if lower than", -0.5, 0.0, -0.1, 0.01)
    bb = c3.slider("'Opaque spot' if this share of the curve is very strong", 0.1, 1.0, 0.5, 0.05)
    update_context(high_ab=float(hi), negative_ab=float(neg), broadband_frac=float(bb))
    status, flags, m = explore_thresholds(s.spectra, s.axis, hi, neg, bb)
    from intelligence.metric_registry import Scope

    tscope = (
        E.tile_scope(ctx["sha"])
        if ctx.get("kind") == "pilot"
        else Scope("UPLOAD", "Uploaded file", "this browser session")
    )
    metric_cards([(compute("qc_warning_rate", tscope, status=status), "with your limits", STATUS_COLORS["Usable with caution"]),
                  (compute("qc_failed_rate", tscope, status=status), "with your limits", STATUS_COLORS["Unusable (no real signal)"]),
                  (compute("high_absorbance_rate", tscope, spectra=s.spectra, cfg=QCConfig(high_ab_threshold=hi)), f"above {hi:.1f}", "#6d4c9f"),
                  (compute("missing_spectra_rate", tscope, spectra=s.spectra), "at least one broken point", "#5e6e72")])  # fmt: skip
    plain = pd.Series(status).map(STATUS_LABELS)
    counts = {k: int((plain == k).sum()) for k in STATUS_COLORS if (plain == k).any()}
    d1, d2 = st.columns([1, 1.3])
    d1.plotly_chart(
        donut_figure(counts, "Quality groups with your limits", f"{s.n:,}<br>spectra"),
        width="stretch",
    )
    groups = {k: m["ab_max"][plain.to_numpy() == k] for k in counts}
    d2.plotly_chart(violin_figure(groups, "Strongest absorbance in each group (wider = more spectra)",
                                  "strongest absorbance (absorbance units)", (hi, f"your limit {hi:.1f}")), width="stretch")  # fmt: skip
    hi_n = int((np.nan_to_num(m["ab_max"], nan=-1) > hi).sum())
    st.markdown(f"**In this selection:** {hi_n:,} of {s.n:,} spectra ({100 * hi_n / max(s.n, 1):.1f}%) have a peak above "
                f"**{hi:.1f}**. Nothing is removed; the groups are shown side by side.")  # fmt: skip
    st.plotly_chart(histogram_figure(m["ab_max"], "Strongest absorbance in each spectrum, this selection",
                                     "strongest absorbance (absorbance units)", zones=_zones(hi),
                                     thresholds=[(hi, f"your limit {hi:.1f}")]), width="stretch")  # fmt: skip
    above = np.where(np.nan_to_num(m["ab_max"], nan=-1) > hi)[0][:4]
    below = np.where(np.nan_to_num(m["ab_max"], nan=99) <= hi)[0][:4]

    def name(i):
        return (
            pixel_name(s.meta.pixel_row[i], s.meta.pixel_col[i])
            if s.has_coordinates()
            else f"spectrum {i}"
        )

    series = [(f"Above the limit: {name(i)}", s.spectra[i], {"color": c}) for i, c in zip(above, ["#b42318", "#c8326b", "#e07a9b", "#c8326b"], strict=False)] + \
             [(f"Within the limit: {name(i)}", s.spectra[i], {"color": c}) for i, c in zip(below, ["#1f6f8b", "#1f6f8b", "#3a9bc1", "#6d4c9f"], strict=False)]  # fmt: skip
    if series:
        st.plotly_chart(spectrum_figure(s.axis, series, s.y_label, f"Spectra above (red tones) and within (blue tones) the limit of {hi:.1f}"),
                        width="stretch")  # fmt: skip
    if s.has_coordinates():
        flagged = [i for i in range(s.n) if flags[i]][:200]
        if flagged:
            st.markdown(
                "**Drill down to an exact spectrum** (first 200 flagged pixels with your limits)"
            )
            dd = pd.DataFrame({"Pixel": [pixel_name(s.meta.pixel_row[i], s.meta.pixel_col[i]) for i in flagged],
                               "Status": [STATUS_LABELS[status[i]] for i in flagged],
                               "Reasons": ["; ".join(FLAG_LABELS.get(f, f) for f in flags[i]) for i in flagged],
                               "Strongest absorbance": [round(float(m["ab_max"][i]), 4) for i in flagged]})  # fmt: skip
            ev = st.dataframe(
                dd,
                hide_index=True,
                width="stretch",
                height=240,
                on_select="rerun",
                selection_mode="single-row",
                key="qc_dd",
            )
            rows_sel = ev.selection.rows if ev is not None else []
            if rows_sel:
                k = flagged[rows_sel[0]]
                from components.linked_selection import select_and_go

                st.button(f"Select {dd.Pixel.iloc[rows_sel[0]]} everywhere and open it on the map", on_click=select_and_go,
                          args=(int(s.meta.pixel_row[k]), int(s.meta.pixel_col[k]), "spatial"))  # fmt: skip
    fl = pd.Series([FLAG_LABELS.get(f, f) for x in flags for f in x]).value_counts()
    if len(fl):
        st.dataframe(
            fl.rename("Number of spectra").rename_axis("Quality note").reset_index(),
            hide_index=True,
            width="stretch",
        )
