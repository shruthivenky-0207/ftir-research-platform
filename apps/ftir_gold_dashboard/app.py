"""FTIR Microplastics dashboard, powered by the Gold layer.

The lab explorer (all its pages) with particle tabs computed by Gavin's dashboard rules
(ftir_platform.gavin, parity-verified at his commit 310f7e8), all reading the CURRENT Gold bundle:
  data/          particle tables (Gavin release verbatim + new Bronze samples under the same rules)
  enhancements/  pixel-level spectra, QC, anomaly scores, preprocessing
Local:   FTIR_GOLD_BUNDLE_DIR=<extracted bundle> streamlit run apps/ftir_gold_dashboard/app.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import streamlit as st

HERE = Path(__file__).resolve().parent
st.set_page_config(page_title="FTIR Microplastics (Gold)", page_icon="🔬", layout="wide")
sys.path.insert(0, str(HERE))

from gold_bundle import ensure_bundle  # noqa: E402


@st.cache_resource(show_spinner="Loading the Gold dashboard bundle...")
def _bundle():
    return ensure_bundle()


BUNDLE, INFO = _bundle()
# Both dashboards read their data paths at import time, so these must be set before any page runs.
os.environ["GOLD_PARTICLE_DIR"] = str(BUNDLE / "data")
os.environ["FTIR_BUNDLE_DIR"] = str(BUNDLE / "enhancements")

# Lab explorer + ftir_platform: copied next to this file in the deployed app, the repository when local.
REPO = HERE.parents[1]
EXPLORER = HERE / "lab_explorer" if (HERE / "lab_explorer").is_dir() else REPO / "dashboard"
SRC = HERE / "src" if (HERE / "src").is_dir() else REPO / "src"
for p in (EXPLORER, SRC):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
# One app in the lab-explorer design; particle tabs use Gavin's rules on Gold (see dashboard/views/particle_*.py).
import runpy  # noqa: E402

runpy.run_path(str(EXPLORER / "app.py"), run_name="__main__")
