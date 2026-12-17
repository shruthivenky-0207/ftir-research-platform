"""Sample identity panel and registry search (verified facts vs filename clues vs unknowns)."""

from __future__ import annotations

import pandas as pd
import streamlit as st
from intelligence import calculation_engine as E
from intelligence.sample_registry import SampleRecord

from .linked_selection import open_tile

TRUST = {"verified (instrument": ("#3f6620", "Instrument"), "verified (project": ("#1b5e77", "Manifest"),
         "computed": ("#6d4c9f", "∑ Computed"), "filename": ("#9a6414", "? Filename clue"),
         "not recorded": ("#5e6e72", "– Not recorded")}  # fmt: skip


def trust_badge(status: str) -> str:
    for k, (c, t) in TRUST.items():
        if status.startswith(k):
            return f'<span class="scope" style="background:{c}">{t}</span>'
    return status


def identity_panel(rec: SampleRecord) -> None:
    st.markdown(f"### 🧾 {rec.display_name}")
    st.caption(f"Original identifier, exactly as stored: `{rec.folder}`")
    if rec.ambiguous_with:
        st.warning(
            "This identifier is shared with: "
            + ", ".join(rec.ambiguous_with)
            + ". Use the full folder name."
        )
    html = [
        '<table class="facts"><tr><th>What</th><th>Value</th><th>Trust</th><th>Source</th></tr>'
    ]
    for f in rec.facts:
        val = str(f.value).replace("<", "&lt;").replace(">", "&gt;")
        html.append(
            f"<tr><td>{f.field}</td><td>{val}</td><td>{trust_badge(f.status)}</td><td class='src'>{f.source}</td></tr>"
        )
    html.append("</table>")
    st.markdown("".join(html), unsafe_allow_html=True)
    st.caption("= recorded by the instrument or a project manifest · ? = read from the folder name only, not confirmed by "
               "the lab · – = not recorded anywhere on this computer (never guessed).")  # fmt: skip


def search_box(key: str = "registry_search") -> None:
    q = st.text_input("Search samples and tiles (sample id, field code, file name, tile fingerprint, Drive id, operator, known issue)",
                      key=key, placeholder="e.g. 261008, RN0706-11, reg4_7, Owytee, truncated")  # fmt: skip
    if not q:
        return
    hits = E.registry().search(q)
    if not hits:
        st.info("No sample or tile matches. Identifiers are matched literally; nothing is guessed.")
        return
    samples = sorted({h.sample_id for h in hits})
    if len(samples) > 1:
        st.caption(
            f"Matches in {len(samples)} samples: "
            + ", ".join(samples)
            + ". Pick the exact record below."
        )
    local = {t.tile_id for r in E.registry().all() for t in r.local_tiles}
    for i, h in enumerate(hits[:10]):
        c1, c2 = st.columns([4, 1])
        c1.markdown(f"**Sample {h.sample_id}** · matched on *{h.matched_on}*: `{h.text}`")
        if h.tile_id and h.tile_id in local:
            c2.button("Open tile", key=f"{key}_open_{i}", on_click=open_tile, args=(h.tile_id,))
        elif h.tile_id:
            c2.caption("not on this computer")


def tiles_table(rec: SampleRecord) -> pd.DataFrame:
    return pd.DataFrame([{"Tile": t.display_name, "File": t.file_name, "Instrument sample name": t.instrument_sample_name,
                          "On this computer": "yes" if t.in_local_slice else "no", "Slice group": t.slice_stratum or "",
                          "Checksum matched Drive": t.checksum_match, "Fingerprint": t.tile_id[:16] + "…"} for t in rec.tiles])  # fmt: skip
