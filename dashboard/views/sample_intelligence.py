"""Page 2: Sample intelligence. Search the registry, read a sample's verified identity, tiles, quality and limits."""

import streamlit as st
from components.explainable_metric import metric_cards
from components.filters import registry
from components.linked_selection import get_context
from components.research_copilot import ask
from components.sample_identity import identity_panel, search_box, tiles_table
from components.theme import intro
from intelligence.metric_registry import Scope, compute
from views import sample_overview


def render(s, ctx):
    st.header("Sample Intelligence")
    intro("Every sample has one identity record built from the instrument's own metadata, the project manifests and "
          "processing records. Parts read only from a folder name are marked <b>? Filename clue</b>; things nobody recorded "
          "are marked <b>– Not recorded</b> and are never guessed.")  # fmt: skip
    search_box()
    reg = registry()
    c = get_context()
    keys = [r.sample_id for r in reg.all()]
    default = keys.index(c.sample_key) if c.sample_key in keys else 0
    key = st.selectbox(
        "Sample profile to show",
        keys,
        index=default,
        format_func=lambda k: reg.get(k).display_name if reg.get(k) else k,
    )
    rec = reg.get(key)
    if rec is None:
        st.warning("This identifier is ambiguous; use the search box.")
        return
    left, right = st.columns([1.5, 1])
    with left:
        identity_panel(rec)
    with right:
        sc = Scope(
            "SAMPLE",
            f"Sample {rec.sample_id} (all its Silver spectra)",
            "reports/phase4_silver_profile.json",
        )
        items = [(compute("sample_completeness", Scope("SAMPLE", f"Sample {rec.sample_id}", "Drive inventory + Silver tile table"),
                          expected=rec.expected_opus_files, decoded=len(rec.tiles)), "decoded ÷ OPUS files in Drive", "#23716a")]  # fmt: skip
        if rec.qc_status_counts:
            items += [(compute("spectrum_count", sc, counts=rec.qc_status_counts), "pixel spectra in Silver", "#1b5e77"),
                      (compute("qc_warning_rate", sc, counts=rec.qc_status_counts), "usable with caution", "#9a6414"),
                      (compute("qc_failed_rate", sc, counts=rec.qc_status_counts), "unusable or set aside", "#9b1c14")]  # fmt: skip
        metric_cards(items, per_row=2)
        st.markdown(f"**Processing stages reached:** {' → '.join(rec.stages)}")
        st.markdown(f"**Gold readiness:** {rec.gold_status}")
        st.markdown("**Known limitations**")
        for lim in rec.limitations:
            st.markdown(f"- {lim}")
        st.markdown(
            "**Files in Google Drive by type:** "
            + ", ".join(
                f"{v:,} × .{k}" for k, v in sorted(rec.file_counts.items(), key=lambda x: -x[1])
            )
        )
        st.markdown("**Ask about this sample**")
        for i, q in enumerate([f"What is sample {rec.sample_id}?", f"What do the numbers in sample {rec.sample_id} mean?",
                               f"Which tiles belong to sample {rec.sample_id}?", "Which samples have incomplete data?"]):  # fmt: skip
            st.button(q, key=f"si_q{i}", on_click=ask, args=(q,), width="stretch")
    if rec.tiles:
        with st.expander(
            f"All {len(rec.tiles):,} decoded tiles of this sample ({len(rec.local_tiles)} on this computer)"
        ):
            st.dataframe(tiles_table(rec), hide_index=True, width="stretch", height=320)
    if s is not None and ctx.get("kind") == "pilot":
        st.divider()
        sample_overview.render(s, ctx)
