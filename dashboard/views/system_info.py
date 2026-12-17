"""System Information: data handling, dataset versions and processing architecture (engineering detail)."""

import json
import platform

import streamlit as st
from components.theme import page_header
from data import local_loader as L
from data import particle_loader as P


def render(s, ctx):
    page_header("System Information", "Scientific Records")
    st.markdown("""
**Data handling.** The platform runs on this computer. It reads local copies of the datasets and does not send
laboratory data to cloud services or AI services. Uploaded files stay in memory for the session.
""")
    cur = {}
    d = P.data_dir()
    if d is not None and (d.parent / "CURRENT.json").exists():
        cur = json.loads((d.parent / "CURRENT.json").read_text())
    rows = [("Particle Analysis Dataset build", cur.get("run_tag", "not loaded")),
            ("Build written", cur.get("written_at", "")[:19].replace("T", " ") + (" UTC" if cur else "")),
            ("Archive SHA-256", cur.get("archive_sha256", "")),
            ("Analysis version (particle criteria)", cur.get("rules_version", P.provenance()["rules"] if d else "")),
            ("Processing library", cur.get("gold_v2_version", "")),
            ("Particles loaded", f"{len(P.particles()):,}" if P.available() else "0"),
            ("Python", platform.python_version()), ("Streamlit", st.__version__)]  # fmt: skip
    st.markdown("### Dataset versions")
    st.table({"Item": [r[0] for r in rows], "Value": [str(r[1]) for r in rows]})
    st.markdown("### Data architecture")
    st.markdown("""
| Presentation name | Engineering layer | Storage |
|---|---|---|
| Original Instrument Records | Bronze (write-once, checksum-verified originals) | Amazon S3 |
| Processed Spectral Dataset | Silver (decoded, validated pixel spectra; Delta) | Amazon S3 via Databricks Unity Catalog |
| Particle Analysis Dataset | Gold (particles, samples, locations, quality; Delta) | Amazon S3 via Databricks Unity Catalog |
| Local working copy | Verified bundle of the above | This computer |
""")
    src = L.available_sources()
    st.markdown("### Local sources")
    st.table({"Source": list(src), "Available": ["yes" if v else "no" for v in src.values()]})
