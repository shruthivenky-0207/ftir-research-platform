"""Particle data quality: Gavin's Data Quality page calculations in the lab-explorer style."""

import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from components import particle_filters as PF
from components.theme import cards, intro
from data import particle_loader as P

from ftir_platform.gavin import rules as R


def render(s, ctx):
    st.header("Particle Quality")
    if not P.available():
        PF.unavailable_notice()
        return
    scope, df = PF.render()
    intro("How trustworthy the particle spectra are, using <b>Gavin's QC rules</b>. These views read every particle in "
          "the selected locations/samples <b>before</b> the quality, confidence, size and polymer filters, because a "
          "quality distribution computed from already-filtered data always looks clean.")  # fmt: skip
    scored = scope[scope["quality_available"]]
    thr = st.session_state.get("pf_quality", R.DEFAULT_QUALITY_THRESHOLD)
    cards([("Particles in scope", f"{len(scope):,}", "selected locations/samples", "#1f6f8b"),
           ("Quality-scored", f"{100 * len(scored) / max(len(scope), 1):.1f}%", "have an 'interpretable' score", "#2a8c82"),
           ("Interpretable", f"{100 * (scored['spectral_quality'] >= thr).mean():.1f}%" if len(scored) else "n/a",
            f"of scored, score ≥ {thr:.2f}", "#4f7a28"),
           ("Failed", f"{int(scope['failed'].sum()):,}", "unclassifiable or signal dropped", "#b42318")])  # fmt: skip
    t1, t2, t3 = st.tabs(["Quality score distribution", "Re-run candidates", "Loader log"])
    with t1:
        if scored.empty:
            st.info("No quality-scored particles in scope.")
        else:
            fig = px.histogram(scored, x="spectral_quality", nbins=40, color_discrete_sequence=["#1f6f8b"],
                               labels={"spectral_quality": "Spectral quality (interpretable probability)"},
                               title="Spectral quality score distribution")  # fmt: skip
            fig.add_vline(
                x=thr,
                line_dash="dash",
                line_color="#b42318",
                annotation_text=f"threshold {thr:.2f}",
            )
            fig.update_layout(height=420, yaxis_title="Particles")
            st.plotly_chart(fig, width="stretch")
            by = (
                scope.groupby("location")
                .agg(scored=("quality_available", "mean"), n=("particle_id", "size"))
                .reset_index()
            )
            by["scored"] *= 100
            f2 = go.Figure(go.Bar(x=by["scored"], y=by["location"], orientation="h", marker_color="#2a8c82",
                                  customdata=by["n"], hovertemplate="%{y}: %{x:.1f}% scored of %{customdata:,}<extra></extra>"))  # fmt: skip
            f2.update_layout(height=max(320, 22 * len(by) + 100), xaxis_title="% of particles quality-scored",
                             title="Quality-score coverage by location")  # fmt: skip
            st.plotly_chart(f2, width="stretch")
    with t2:
        st.caption(f"Flags samples with < {R.LOW_PARTICLES} particles, < {R.LOW_SCORED_PCT:.0f}% quality-scored, or "
                   f"< {R.LOW_INTERPRETABLE_PCT:.0f}% interpretable among scored particles (Gavin's thresholds).")  # fmt: skip
        summ = R.build_sample_summary(scope)
        flags = R.rerun_flags(summ) if len(summ) else summ
        flagged = flags[flags["any_flag"]] if len(flags) else flags
        if len(flagged) == 0:
            st.success("No samples currently meet the re-run-candidate thresholds.")
        else:
            st.dataframe(flagged[["location", "sample", "n_particles", "pct_quality_scored", "pct_interpretable",
                                  "rerun_reasons"]].rename(columns={"rerun_reasons": "Why flagged"}),
                         hide_index=True, width="stretch")  # fmt: skip
    with t3:
        log = P.load_log()
        st.text("\n".join(log[-300:]) if log else "No loader log in this bundle.")
